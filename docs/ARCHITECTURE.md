# Architecture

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

## Components

| Service | Role |
|---|---|
| **nginx** (`frontend`) | Serves the built SPA; proxies `/api`, `/docs` to FastAPI (SSE unbuffered) and `/media/*` to storage via Toxiproxy. Config is an envsubst template so production can drop Toxiproxy. |
| **api** | FastAPI. Owns video/job metadata, validates uploads, issues presigned URLs, enqueues jobs, streams job progress (SSE). Never touches video bytes after upload. |
| **worker** | Celery worker with FFmpeg. Runs the pipeline; embedded beat scheduler runs the stale-job reaper every 60 s. |
| **postgres** | `videos`, `encoding_jobs`, `renditions` (Alembic migrations, run by the one-shot `migrate` service). |
| **redis** | Celery broker; also backs the upload rate limiter. |
| **seaweedfs** | Single-node S3 gateway for local dev. Anonymous read only on `videos/*`. |
| **storage-init** | One-shot: creates the bucket (idempotent). |
| **toxiproxy** | TCP proxy in front of storage. The demo panel adds `bandwidth`/`latency` toxics. |

## Request flows

### Upload
- **≤ 64 MB**: `POST /videos/upload` (multipart). Starlette spools the body to a temp file;
  boto3 streams it to `uploads/{id}/{filename}` in chunks. Never fully in memory.
- **> 64 MB**: `POST /videos/upload/presign` creates an S3 multipart upload and returns one
  presigned `UploadPart` URL per 16 MB part. The browser PUTs up to 4 parts in parallel directly to
  storage, collects `ETag`s, and calls `POST /videos/upload/complete`. Presigned URLs are generated
  against `S3_PUBLIC_ENDPOINT_URL` because the host is part of the SigV4 signature.

### Encoding job
`POST /jobs` → row in `QUEUED` → Celery task (`acks_late`) → pipeline:

| Stage | What happens | Progress band |
|---|---|---|
| `PROBING` | download source to a temp dir; `ffprobe` → duration, size, fps, codecs, rotation. No video stream / corrupt → `FAILED` (no retry). | 0–3% |
| `TRANSCODING` | one FFmpeg process: decode once, `split` into N scaled branches, libx264 + AAC, aligned GOPs, DASH muxer writing fMP4 segments + `manifest.mpd` + HLS playlists. `-progress pipe:1` parsed → DB every ≥1 s. Cancellation polled every 2 s; FFmpeg is terminated. | 3–85% |
| `PACKAGING` | rewrite HLS master (per-variant audio groups, `AVERAGE-BANDWIDTH`, `CODECS`), tidy media playlists for VOD, verify every rendition has segments, thumbnail + poster + 10×10 sprite. | 85–90% |
| `UPLOADING` | clear old outputs (retries), upload with `Content-Type` + `Cache-Control` (manifests `max-age=10`, segments `immutable`, 1 year). | 90–100% |
| `READY` | renditions written, video gets manifest/image keys, metrics stored on the job. | 100% |

### Job state machine

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> PROBING
    PROBING --> TRANSCODING
    TRANSCODING --> PACKAGING
    PACKAGING --> UPLOADING
    UPLOADING --> READY
    QUEUED --> FAILED
    PROBING --> FAILED
    TRANSCODING --> FAILED
    PACKAGING --> FAILED
    UPLOADING --> FAILED
    QUEUED --> CANCELLED
    PROBING --> CANCELLED
    TRANSCODING --> CANCELLED
    PACKAGING --> CANCELLED
    UPLOADING --> CANCELLED
    FAILED --> QUEUED: retry
    CANCELLED --> QUEUED: retry
    READY --> [*]
```

All transitions go through `app/domain/states.py::assert_transition`; the API returns
`409 invalid_state_transition` for anything else.

### Playback
Players fetch `master.m3u8` / `manifest.mpd` and segments from `MEDIA_PUBLIC_BASE_URL`:
`/media/<bucket>/videos/...` locally (nginx → Toxiproxy → SeaweedFS), or a CloudFront domain in prod.

## Storage layout

```
uploads/{video_id}/{filename}              raw upload (private)
videos/{video_id}/cmaf/manifest.mpd        DASH manifest      ┐ same fMP4 segments
videos/{video_id}/cmaf/master.m3u8         HLS master         ┘
videos/{video_id}/cmaf/media_{n}.m3u8      HLS media playlists (video 0..k-1, audio k..2k-1)
videos/{video_id}/cmaf/init-{n}.m4s        initialization segments
videos/{video_id}/cmaf/chunk-{n}-{seq}.m4s media segments (4 s)
videos/{video_id}/images/{thumbnail,poster,sprite}.jpg
```

Raw uploads live under a separate prefix so one rule (`public read on videos/*`) publishes playback
assets without exposing originals: the same idea works as an S3 bucket policy or CloudFront OAC.

## Keyframe alignment (why ABR switches are seamless)

A player can only switch renditions at a point where the new rendition can be decoded from
scratch, i.e. an IDR frame at the start of a segment. If 720p had a keyframe at 4.00 s but 1080p at
4.13 s, switching would show garbage or require re-buffering. StreamForge forces alignment:

- `-g {fps × seg}` and `-keyint_min {fps × seg}` (fixed GOP; 120 frames for 30 fps / 4 s)
- `-sc_threshold 0` (no extra keyframes on scene cuts that would shift GOPs)
- `-force_key_frames expr:gte(t,n_forced*4)` (IDR exactly every 4 s even for odd frame rates)
- all of the above set **once** for all outputs of one FFmpeg process

`tests/integration/test_pipeline.py::test_keyframes_are_aligned_across_renditions` encodes a real
clip and asserts every rendition's `#EXTINF` list is identical; `scripts/smoke_test.py` checks the
same on the live stack.

## Single decode pass: trade-offs

```
ffmpeg -i in.mp4 -filter_complex "[0:v]split=4[s0][s1][s2][s3];[s0]scale…[v0];…" \
       -map [v0] -map [v1] -map [v2] -map [v3] -map 0:a:0 ×4 … -f dash manifest.mpd
```

| | Single process + `split` (used) | One process per rendition |
|---|---|---|
| Decode cost | once | N times |
| Frame sync across renditions | guaranteed | relies on identical settings |
| Parallelism | threads within one machine | across machines |
| Failure blast radius | whole ladder | one rendition |

## Crash safety

- `task_acks_late` + `task_reject_on_worker_lost`: if a worker dies the broker re-delivers the task;
  the pipeline detects a job already mid-pipeline and restarts it from `QUEUED`.
- **Stale-job reaper** (Celery beat, every 60 s): jobs in an in-flight stage with no progress update
  for `STALE_JOB_TIMEOUT_SECONDS` (15 min) are marked `FAILED` with a clear message and can be retried.
- Temp directories are removed in `finally`; FFmpeg gets a duration-scaled timeout.
- Transient storage errors retry inside the worker (4 attempts, exponential backoff) and then at the
  Celery level (10 s, 20 s, 40 s). Bad input (`ProbeError`, FFmpeg errors) is never retried.

## Observability

- JSON logs on stdout (`LOG_JSON=true`) with `request_id` (from/into `X-Request-ID`) and `job_id`
  bound via contextvars, so one grep follows a request through the API and a job through the worker.
- `GET /health` (liveness) and `GET /api/v1/ready` (DB, Redis, storage; 503 when degraded).
- Per-job metrics persisted on the job: download/encode/package/upload seconds, speed vs realtime,
  segment count, output bytes.
