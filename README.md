<div align="center">

# StreamForge

**Upload a video, get adaptive HLS + MPEG-DASH streaming out: transcoding pipeline, ABR player and network-throttling tests, end to end.**

[![CI](https://github.com/RafatMomin/streamforge/actions/workflows/ci.yml/badge.svg)](https://github.com/RafatMomin/streamforge/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![React 18](https://img.shields.io/badge/react-18-61DAFB?logo=react&logoColor=black)
![FFmpeg](https://img.shields.io/badge/ffmpeg-7-007808?logo=ffmpeg&logoColor=white)
![Docker Compose](https://img.shields.io/badge/docker-compose-2496ED?logo=docker&logoColor=white)

![StreamForge demo: Sintel starts on a throttled ~500 kbps link at low quality, ABR climbs to 1080p when bandwidth returns, then manual 360p / 1080p locks](docs/images/demo.gif)

<sub>Demo: the <i>Sintel</i> trailer starts on a throttled ~500 kbps link (ABR picks a low rendition), bandwidth is restored (ABR climbs to 1080p on its own), then the quality is locked to 360p and 1080p by hand. Recorded with Playwright from the real app.</sub>

</div>

StreamForge ingests a video, transcodes it with FFmpeg into a four-rung H.264/AAC ladder
(360p → 1080p) with **keyframe-aligned fMP4 segments**, and publishes **one set of segments
referenced by both an HLS master playlist and a DASH manifest**. A React player switches between
**hls.js** and **dash.js** behind a single adapter, shows live ABR telemetry, and can throttle
its own media path through Toxiproxy so you can watch adaptive bitrate react in real time.
Playwright tests drive Chrome through a bandwidth profile and the charts below come from those runs.

## See the ladder: same frame, four qualities

The *Sintel* trailer (52 s, 1080p24) was uploaded through the app and encoded in **9.0 s
(5.8× realtime)**. These are frames pulled from the HLS renditions the pipeline actually produced,
upscaled to 1080p the way a full-screen player would show them:

![The same Sintel frame from the 360p, 480p, 720p and 1080p renditions](docs/images/quality-ladder.png)

<table>
<tr>
<td width="55%"><img src="docs/images/quality-zoom.gif" alt="Zoomed crop cycling 360p, 480p, 720p, 1080p"></td>
<td>Zoomed into the highlighted box: beard strands and skin texture are smeared at
<b>360p · 800 kbps</b> and sharp at <b>1080p · 5 Mbps</b>. That is the trade the player makes
every few seconds: when bandwidth drops it accepts the soft image instead of freezing.
<br><br>Regenerate with <code>python scripts/quality_compare.py --title Sintel --at 13</code>.</td>
</tr>
</table>

![Side-by-side zoomed crops at each rendition](docs/images/quality-zoom.png)

<sub><i>Sintel</i> © copyright Blender Foundation | <a href="https://durian.blender.org">durian.blender.org</a>, licensed under
<a href="https://creativecommons.org/licenses/by/3.0/">CC BY 3.0</a>. The video itself is not
stored in this repository; download it from the Blender Foundation to reproduce.</sub>

## Features

- **Upload**: drag and drop, client-side validation, streamed multipart upload, or **presigned S3
  multipart upload** (parallel parts straight from the browser to storage) for files > 64 MB
- **Asynchronous transcoding**: Celery + Redis workers; the API never blocks on FFmpeg
- **Single-decode encoding ladder**: one FFmpeg process, `split` filter, four renditions, never upscales
- **CMAF-style packaging**: fMP4 segments shared by `master.m3u8` (HLS) and `manifest.mpd` (DASH)
- **Job state machine**: `QUEUED → PROBING → TRANSCODING → PACKAGING → UPLOADING → READY`
  (or `FAILED` / `CANCELLED`), enforced in one place, with live progress parsed from
  `ffmpeg -progress`, delivered by **Server-Sent Events** (polling fallback)
- **Failure handling**: bad input fails fast with the ffprobe/FFmpeg stderr tail; storage hiccups
  retry with exponential backoff; cancel kills FFmpeg mid-encode; a **stale-job reaper** plus
  `acks_late` stops crashed workers from leaving jobs stuck
- **Player**: HLS/DASH toggle, `Auto (720p)`-style quality menu with manual lock, *stats for
  nerds*, live bitrate/buffer charts with switch markers, error recovery, Safari native HLS fallback
- **Network simulation (demo)**: one-click 4G / 3G / 500 kbps presets that throttle media delivery
  through Toxiproxy (measured within 2% of target, see [TESTING](docs/TESTING.md#toxiproxy))
- **Production-minded**: versioned REST API with uniform error envelope, structured JSON logs with
  request/job correlation, rate-limited uploads, readiness probes, non-root multi-stage images,
  S3/CloudFront deployment guide with least-privilege IAM

## Architecture

```mermaid
flowchart LR
    B["Browser<br/>React · hls.js · dash.js"] -->|"UI, /api, /media"| N[Nginx]
    N -->|"/api"| A[FastAPI]
    N -->|"/media (throttleable)"| T[Toxiproxy]
    T --> S[("S3 storage<br/>SeaweedFS locally<br/>AWS S3 in prod")]
    B -. "presigned multipart PUT" .-> S
    A --> P[(PostgreSQL)]
    A -->|enqueue| R[(Redis)]
    R --> W["Celery worker<br/>ffprobe → FFmpeg → package"]
    W --> P
    W <-->|"source in / segments out"| S
```

The API owns metadata and job state in Postgres and hands work to Celery through Redis. Workers
download the source, encode and package it, then upload the segments, manifests and thumbnails
back to S3 with the correct `Content-Type` and `Cache-Control`. Players read media directly from
storage (through Nginx → Toxiproxy locally, or a CDN in production), so the API never streams video
bytes. Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## How ABR works here

1. **Encoding ladder.** Each upload becomes up to four renditions (see table). A rendition is
   skipped if it would be larger than the source; nothing is upscaled.

   | Rendition | Resolution | Video  | Max rate | Buffer | Audio |
   |-----------|------------|--------|----------|--------|-------|
   | 360p      | 640×360    | 800k   | 856k     | 1200k  | 96k   |
   | 480p      | 854×480    | 1400k  | 1498k    | 2100k  | 128k  |
   | 720p      | 1280×720   | 2800k  | 2996k    | 4200k  | 128k  |
   | 1080p     | 1920×1080  | 5000k  | 5350k    | 7500k  | 192k  |

2. **Segments.** Every rendition is cut into 4-second fMP4 segments. All renditions put an IDR
   keyframe at exactly the same timestamps (fixed GOP = fps × 4, scene-cut detection off, forced
   keyframes every 4 s), so segment *N* of 360p and segment *N* of 1080p cover the same moment
   and the player can jump between them at any boundary without a glitch.
3. **Manifests.** `master.m3u8` (HLS) and `manifest.mpd` (DASH) both list the renditions with
   their bitrates and resolutions and point at the **same** segment files.
4. **The player decides.** hls.js and dash.js measure how fast segments download and how much
   video is buffered, then request the next segment from the highest rendition the network can
   sustain. Bandwidth drops → smaller segments; bandwidth recovers → it climbs back up.

## ABR test results

Playwright plays the 180 s test video in Google Chrome while CDP `Network.emulateNetworkConditions`
steps the link **20 Mbps → 1.5 Mbps → 400 kbps → 20 Mbps** (30 s each). Every 500 ms it records the
rendition being **downloaded** (the ABR decision) and the rendition **on screen**, plus buffer and
stalls. Raw timelines: [`docs/results/`](docs/results). Reproduce with `make e2e`.

| Player (protocol) | Switch-down decided | Lower quality on screen | Recovery decided | Higher quality on screen | Stalls (total) |
|---|---|---|---|---|---|
| dash.js (DASH) | 14.3 s after drop | 38.5 s | 0.7 s after recovery | 6.4 s | 1 (1.16 s) |
| hls.js (HLS)   | 18.0 s after drop | 34.9 s | 2.2 s after recovery | 18.2 s | 3 (1.15 s total) |

Numbers are from the final run on a fresh clone. dash.js was stable across runs (identical to
±0.1 s in an earlier run); hls.js varied more (switch-down decision 18.0 vs 20.6 s, total
stall 1.15 vs 5.17 s).

![DASH ABR timeline](docs/images/abr-dash.png)
![HLS ABR timeline](docs/images/abr-hls.png)

**Reading the numbers.** When bandwidth drops, each player is sitting on ~30 s of buffered 1080p,
and its estimate only updates when a segment finishes downloading. A 4 s 1080p segment (~2.6 MB)
takes ~14 s at 1.5 Mbps. That is why the *decision* lags, and why the already-buffered 1080p keeps
playing (the *on screen* column) until the buffer drains. 400 kbps is below the lowest rendition
(~900 kbps with audio), so a short rebuffer there is expected. On recovery dash.js uses
fast-switching to replace buffered low-quality segments; hls.js climbs more conservatively.
Both players are configured with the same 30 s forward-buffer target so the comparison is fair
(hls.js otherwise buffers by bytes, ~90 s here).

## Quick start

Prerequisites: Docker with Compose v2. (FFmpeg and Python 3.12 only to generate the sample video.)

```bash
git clone https://github.com/RafatMomin/streamforge.git && cd streamforge
cp .env.example .env
docker compose up --build          # UI → http://localhost:8080 · API docs → http://localhost:8080/docs
python scripts/make_sample_video.py && python scripts/smoke_test.py samples/sample_1080p_60s.mp4
```

The last line generates a 60 s 1080p test pattern, uploads it, waits for the job, verifies both
manifests, and prints a `watch:` link. Or just drag any video onto the Upload page: phone clips
(including portrait and iPhone HEVC `.mov`), screen recordings, anything up to 2 GB.

To reproduce the Sintel showcase:
```bash
curl -L -o samples/sintel.mp4 https://download.blender.org/durian/trailer/sintel_trailer-1080p.mp4
python scripts/smoke_test.py samples/sintel.mp4 --title "Sintel (Blender Foundation) trailer"
```

`make help` lists everything else (`make test`, `make lint`, `make e2e`, `make throttle-demo` …).

## Performance (measured)

On an Intel i7-13700K (Docker Desktop/WSL2, 16 vCPUs), `FFMPEG_PRESET=veryfast`:

| Source | Encode (4 renditions, 1 FFmpeg pass) | Speed | Whole job (download → ready) | Output |
|---|---|---|---|---|
| 60 s 1080p30 | 11.35 s (median of 5; range 11.1–13.2) | 5.3× realtime | 14.0 s | 60 segments, 142 files, 77 MB |
| 180 s 1080p30 | 33.9 s (median of 3; range 32.5–38.9) | 5.3× realtime | ~40 s | 180 segments, 382 files |
| 52 s 1080p24 (*Sintel* trailer, real film) | 9.0 s (1 run) | 5.8× realtime | — | 56 segments |

## API overview

Full interactive docs at **`/docs`** (Swagger UI). All errors: `{"error": {"code", "message", "details"}}`.

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/v1/videos/upload` | Multipart upload, streamed to storage (rate-limited) |
| `POST` | `/api/v1/videos/upload/presign` | Start presigned S3 multipart upload |
| `POST` | `/api/v1/videos/upload/complete` | Complete it |
| `GET`  | `/api/v1/videos` · `/api/v1/videos/{id}` | List / detail with manifest URLs + renditions |
| `DELETE` | `/api/v1/videos/{id}` | Delete video and all storage objects |
| `POST` | `/api/v1/jobs` | Submit encoding job (idempotent while one is active) |
| `GET`  | `/api/v1/jobs` · `/api/v1/jobs/{id}` | List (filter by status/video) / status + progress |
| `GET`  | `/api/v1/jobs/{id}/events` | Server-Sent Events progress stream |
| `POST` | `/api/v1/jobs/{id}/retry` · `/cancel` | Retry failed/cancelled · cancel active |
| `GET/PUT` | `/api/v1/network/profile` | Demo: read / set Toxiproxy throttle preset |
| `GET`  | `/health` · `/api/v1/ready` | Liveness · readiness (DB, Redis, storage) |

More: [docs/API.md](docs/API.md).

## Tech stack

| Layer | Choice |
|---|---|
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic |
| Jobs | Celery + Redis (`acks_late`, beat-scheduled stale-job reaper) |
| Media | FFmpeg 7 + ffprobe (libx264, AAC, DASH muxer with HLS playlists) |
| Storage | S3 via boto3 · **SeaweedFS** S3 gateway locally · AWS S3 (+ CloudFront) in prod |
| Database | PostgreSQL 16 |
| Frontend | React 18, TypeScript, Vite, Tailwind, hls.js, dash.js, Recharts |
| Testing | pytest (+ moto, real FFmpeg), Vitest + Testing Library, Playwright (CDP throttling) |
| Infra | Docker multi-stage, Docker Compose, Nginx, Toxiproxy, GitHub Actions |
| Quality | ruff, black, mypy `--strict`, ESLint, Prettier, `tsc --noEmit`, pre-commit |

## Design decisions and trade-offs

- **Shared CMAF segments vs separate HLS + DASH outputs.** One fMP4 segment set referenced by both
  manifests halves storage and CDN cache footprint and guarantees both protocols play identical
  bytes. FFmpeg's DASH muxer writes HLS playlists for the same segments; a small post-processing
  step rewrites the HLS master so each variant gets its *own* audio rendition (FFmpeg puts all
  audio in one group) and tidies media playlists for VOD. Fallback to separate outputs was not
  needed; both players are verified against the same files in CI-style Playwright runs.
- **Keyframe alignment.** Fixed GOP of `fps × segment_duration`, `-sc_threshold 0` and
  `-force_key_frames` on segment boundaries, applied once to all outputs of the single FFmpeg
  process so the renditions cannot drift. A test asserts identical `#EXTINF` lists across renditions.
- **Single decode + `split` vs one FFmpeg per rendition.** Decoding the source once and fanning out
  saves CPU and I/O (decode is shared), and keeps renditions frame-synchronous. The cost: one process
  failing fails the whole ladder, and renditions cannot be spread across machines. For a per-title /
  distributed encoder you'd split per rendition (or per chunk) instead.
- **854×480 and the DASH aspect-ratio rule.** DASH requires one display aspect ratio per adaptation
  set; 854×480 is 427:240, not 16:9, which FFmpeg rejects. Rungs keep the spec's frame size but are
  stamped with a 16:9 DAR (`setdar`), i.e. a 1280:1281 sample aspect ratio: visually identical.
- **Celery vs in-process background tasks.** Transcoding is CPU-heavy and long; running it in the API
  process would starve request handling and lose work on restart. Celery gives a durable queue,
  independent scaling of workers, retries and `acks_late` redelivery after crashes.
- **Presigned multipart uploads.** Large files go browser → S3 directly in parallel 16 MB parts, so
  the API never proxies gigabytes. Smaller files use a plain streamed multipart POST (simpler, and
  still never fully buffered in memory).
- **Why SeaweedFS locally (and not MinIO).** The spec called for MinIO, but MinIO's repository was
  archived and its images are no longer published. SeaweedFS is a maintained, Apache-2.0 S3 server
  that supports what we need: scoped anonymous read (`videos/*` only, raw uploads stay private),
  browser CORS exposing `ETag`, and multipart uploads. Because the code is plain S3/boto3, switching
  to AWS S3 is env vars only.
- **Toxiproxy for the demo, CDP for the tests.** Toxiproxy throttles the real network path for
  every viewer (nice for demos), but limits apply per connection. The assertions use Chrome's
  DevTools throttling, which is per-browser and precise.

## Testing

| Suite | Count | What it covers |
|---|---|---|
| Backend (pytest) | 130 tests · 93% line coverage | ladder selection, state machine, FFmpeg command builder, progress parsing, packaging, key layout, config, API endpoints & error paths, **upload → job → READY with real FFmpeg**, keyframe alignment, cancel mid-encode, retries |
| Frontend (Vitest) | 42 tests | quality selector, hls.js / dash.js adapters (mocked engines), `usePlayer` hook, upload flow states, pages, API client |
| End-to-end (Playwright, Chrome) | 5 tests | HLS + DASH playback, manual/auto quality, ABR under throttling (both protocols) |

```bash
make test     # backend + frontend
make lint     # ruff, black, mypy, eslint, prettier, tsc
make e2e      # needs the stack running; ~6 min
```

How to reproduce everything, including the charts: [docs/TESTING.md](docs/TESTING.md).
Deploying to AWS (S3 + CloudFront + EC2): [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Roadmap

- HEVC / AV1 ladders with codec-aware manifests (`SUPPLEMENTAL-CODECS`, multiple adaptation sets)
- Per-title encoding: complexity analysis to pick ladder bitrates per video
- DRM (CENC with Widevine/FairPlay via Shaka Packager) and CloudFront signed URLs/cookies
- Low-latency CMAF chunks and live ingest (SRT/RTMP)
- Chunked/distributed encoding across workers; GPU (NVENC) workers
- Kubernetes manifests with KEDA autoscaling on queue depth; OpenTelemetry tracing
- QoE beacons from the player (startup time, rebuffer ratio) feeding a dashboard

## Author

**Rafat Momin** · Computer Engineering, Iowa State University
[LinkedIn](https://linkedin.com/in/rafatmomin) · [GitHub](https://github.com/RafatMomin) · Email: _your-email@example.com_

Licensed under the [MIT License](LICENSE).
