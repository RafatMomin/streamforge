# Testing

| Layer | Tool | Where | Count |
|---|---|---|---|
| Backend unit + integration | pytest, pytest-asyncio, httpx, moto, **real FFmpeg** | `backend/tests` | 130 tests, 93% line coverage |
| Frontend | Vitest + React Testing Library | `frontend/tests` | 42 tests |
| End-to-end | Playwright (Google Chrome) | `tests/e2e` | 5 tests (+ demo recorder) |

## Backend

```bash
cd backend
python -m venv .venv && .venv/bin/pip install -e ".[dev]"    # Windows: .venv\Scripts\...
.venv/bin/pytest --cov=app                                     # needs ffmpeg on PATH
.venv/bin/pytest -m "not slow"                                 # skip real-FFmpeg tests
```

By default tests use a SQLite file and moto's in-memory S3, so they run anywhere. CI runs the same
suite against **PostgreSQL 16** (`DATABASE_URL=postgresql+asyncpg://…`) and also checks that the
Alembic migration upgrades, downgrades and re-upgrades cleanly.

What is covered:

- **Unit**: ladder selection (no upscaling, portrait, subsets), state machine (every legal/illegal
  transition), FFmpeg command builder (asserts the exact args: split, GOP, bitrates, maps, DASH/HLS
  flags), `-progress` parser, ffprobe parsing (rotation, cover art, corrupt), HLS master rewrite,
  key layout + content types / cache headers, config parsing, Toxiproxy client, rate limiter,
  Celery task retry/backoff behaviour.
- **Integration**: every endpoint incl. error envelopes, validation, rate limiting, presigned
  multipart flow, idempotent job submit, cancel/retry transitions, SSE stream, stale-job reaper.
- **Slow (real FFmpeg)**: upload → job → `READY`; checks renditions (no 1080p for a 720p source),
  manifests, content types, cache headers, MPD structure, images, **identical segment timelines across
  renditions** (keyframe alignment), video without audio, corrupt input (fails, no retry),
  FFmpeg failure (stderr tail saved), storage outage (transient), cancel mid-encode (FFmpeg killed,
  nothing uploaded).

## Frontend

```bash
cd frontend && npm ci
npm test                  # or: npx vitest run --coverage
npm run lint && npm run typecheck && npm run format:check
```

Covers the quality selector (Auto label, manual lock, back to Auto), both player adapters against
mocked hls.js/dash.js (level mapping, download vs rendered level, error recovery, cleanup), the
`usePlayer` hook (timeline sampling, switch markers, unmount cleanup), the upload flow (validation,
progress, job tracking, failure + retry), Library/Jobs pages, network panel and the API client.

## End-to-end and ABR throttling

Requirements: the stack running (`make up`), Google Chrome (Playwright's bundled Chromium lacks
H.264/AAC decoders), Node 20+, FFmpeg + Python for the sample video.

```bash
python scripts/make_sample_video.py --duration 180 --out samples/abr_1080p_180s.mp4
python scripts/smoke_test.py samples/abr_1080p_180s.mp4 --title "ABR test pattern (180s)"
cd tests/e2e && npm ci && npx playwright install chrome
npx playwright test                 # playback.spec.ts + abr.spec.ts (~5 min)
cd ../.. && python scripts/plot_abr.py   # docs/images/abr-{hls,dash}.png (needs matplotlib)
```
(or `make e2e`). A GitHub Actions workflow (`e2e.yml`) runs the same thing on demand / weekly.

### `playback.spec.ts`
For HLS and DASH: the quality menu lists Auto + 360p/480p/720p/1080p, playback advances, the Auto
label shows the playing rendition, locking 360p makes the *rendered* resolution 640×360, and
returning to Auto climbs again. Set `SCREENSHOTS=1` to refresh the README screenshots.

### `abr.spec.ts`
1. Finds a READY video ≥ 130 s and resets the Toxiproxy throttle.
2. Opens a CDP session and applies `Network.emulateNetworkConditions`:
   **20 Mbps (30 s) → 1.5 Mbps (30 s) → 400 kbps (30 s) → 20 Mbps (30 s)**, 20 ms latency.
3. Samples every 500 ms from the player adapter (exposed read-only on `window.__streamforge`):
   rendition **downloading** (hls.js `LEVEL_SWITCHING`, dash.js `QUALITY_CHANGE_REQUESTED`), rendition
   **on screen** (hls.js `FRAG_CHANGED`, dash.js `QUALITY_CHANGE_RENDERED`), buffer ahead, bandwidth
   estimate; and stall intervals from the `<video>` element (`waiting` → `playing`).
4. Writes `docs/results/abr-<protocol>.json` (summary + full timeline) and asserts:
   - reaches ≥ 720p on 20 Mbps
   - ABR decides to switch down before the 400 kbps phase ends, downloads ≤ 480p at 400 kbps
   - the lower rendition actually reaches the screen
   - ABR switches back up after recovery and the higher rendition reaches the screen
   - total rebuffering ≤ 15 s (`ABR_MAX_STALL_SECONDS`)

Knobs: `ABR_VIDEO_ID`, `ABR_PHASE_SECONDS`, `ABR_MAX_STALL_SECONDS`, `BASE_URL`, `PW_CHANNEL`.

### Latest results (committed in `docs/results/`)

| | dash.js | hls.js |
|---|---|---|
| Top rendition on 20 Mbps | 1080p | 1080p |
| Switch-down decision after 20→1.5 Mbps | 14.3 s | 18.0 s |
| Lower rendition on screen | 38.5 s | 34.9 s |
| Lowest rendition downloaded at 400 kbps | 360p | 360p |
| Recovery decision after 400k→20 Mbps | 0.7 s | 2.2 s |
| Higher rendition on screen | 6.4 s | 18.2 s |
| Stalls | 1 (1.16 s) | 3 (1.15 s total, longest 0.56 s) |

From the final run on a fresh clone. An earlier run gave the same dash.js numbers (±0.1 s);
hls.js varied more (decision 20.6 s, on screen 34.5 s / 14.2 s, stalls 5.17 s total).

Why the decision takes 14–21 s: when the link drops, each player holds ~30 s of buffered 1080p and
is idle (buffer full). Its estimate only changes when the next 4 s 1080p segment (~2.6 MB) finishes,
which takes ~14 s at 1.5 Mbps; in these runs dash.js committed to the lower rendition 4–6 s before
hls.js. The on-screen switch then waits for buffered 1080p to play out. A smaller buffer target or shorter
segments shorten this at the cost of more rebuffering risk on noisy links.

Both players are configured with a 30 s forward-buffer target (hls.js `maxBufferLength` and
`maxMaxBufferLength` = 30; dash.js `bufferTimeAtTopQuality` = 30). Without the cap hls.js buffers by
size (60 MB ≈ 90 s of 1080p here) and the HLS run measured mostly buffer drain, not ABR.

## Toxiproxy

`scripts/throttle_demo.py --measure` steps the live media path through the same profile and
downloads a 1080p segment through nginx in each phase. Measured on the dev machine:

| Cap | Measured through nginx → Toxiproxy → storage |
|---|---|
| 20 Mbps | 19,755 kbps |
| 1.5 Mbps | 1,496 kbps |
| 400 kbps | 392 kbps |
| 20 Mbps | 19,712 kbps |

The bandwidth toxic is per TCP connection, so a player fetching audio and video in parallel can
exceed the cap; that's why the automated assertions use CDP throttling instead.

## Smoke test against a running stack

```bash
python scripts/smoke_test.py samples/sample_1080p_60s.mp4
```
Presigned multipart upload → job → READY, then fetches every playlist, the MPD and a segment
through `/media`, and checks: variants = DASH representations, identical segment timelines (keyframe
alignment), `static` MPD, content types, immutable segment caching, and that the raw upload is
**not** publicly readable (403). Results in `results/smoke_<name>.json`.
