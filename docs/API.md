# API

Base path: `/api/v1`. Interactive docs: **`/docs`** (Swagger UI) and `/redoc`; raw spec at `/openapi.json`.

## Conventions

- JSON in and out, UUIDs for ids, ISO-8601 UTC timestamps.
- Every error uses one envelope:

  ```json
  {"error": {"code": "invalid_state_transition", "message": "Cannot move job from READY to CANCELLED",
             "details": {"from": "READY", "to": "CANCELLED"}}}
  ```

  | Status | `code` |
  |---|---|
  | 404 | `not_found` |
  | 409 | `conflict`, `invalid_state_transition` |
  | 413 | `payload_too_large` |
  | 415 | `unsupported_media_type` |
  | 422 | `validation_error` (with per-field `details`) |
  | 429 | `rate_limited` (`details.retry_after_seconds`) |
  | 503 | `service_unavailable` |

- Every response carries `X-Request-ID` (echoed if you send one) for log correlation.
- Lists are paginated with `limit` / `offset` and return `{items, total, limit, offset}`.

## Videos

### `POST /videos/upload`
`multipart/form-data` with `file` (required) and `title` (optional). Rate-limited per client IP
(`UPLOAD_RATE_LIMIT_PER_MINUTE`, default 20). Max `MAX_UPLOAD_BYTES` (default 2 GiB).

```bash
curl -F "file=@clip.mp4;type=video/mp4" -F title="My clip" localhost:8080/api/v1/videos/upload
```
→ `201` `Video` with `status: "UPLOADED"`.

### `POST /videos/upload/presign` → `POST /videos/upload/complete`
For large files. Request `{filename, content_type, size_bytes, title?}` →
`{video_id, key, upload_id, part_size, parts: [{part_number, url}]}`.
`PUT` each byte range to its URL, keep the `ETag` response header, then
`POST /videos/upload/complete {video_id, parts: [{part_number, etag}]}` → `Video` (`UPLOADED`).

### `GET /videos?status=&limit=&offset=` · `GET /videos/{id}`
```json
{
  "id": "52c8be3f-…", "title": "Sample 1080p (60s)", "status": "READY",
  "duration_seconds": 60.0, "source_width": 1920, "source_height": 1080, "source_fps": 30.0,
  "hls_url": "/media/streamforge/videos/52c8be3f-…/cmaf/master.m3u8",
  "dash_url": "/media/streamforge/videos/52c8be3f-…/cmaf/manifest.mpd",
  "thumbnail_url": "…/images/thumbnail.jpg", "poster_url": "…", "sprite_url": "…",
  "renditions": [
    {"name": "360p", "width": 640, "height": 360, "video_bitrate": 800000,
     "audio_bitrate": 96000, "codec": "avc1.64001e", "segment_count": 15}
  ],
  "latest_job": {"id": "…", "status": "READY", "progress": 100.0, "…": "…"}
}
```

### `DELETE /videos/{id}`
Cancels active jobs, aborts unfinished multipart uploads, deletes `uploads/{id}/` and
`videos/{id}/` from storage, removes the rows. `204`.

## Jobs

### `POST /jobs`
```json
{"video_id": "…", "renditions": ["360p", "720p"], "segment_duration": 4}
```
Both options are optional (defaults: every rung up to the source size; `SEGMENT_DURATION_SECONDS`).
Returns `201` with the new job, or **`200` with the existing job if one is already active** for the
video (idempotent).

### `GET /jobs/{id}`
```json
{"id": "…", "video_id": "…", "status": "TRANSCODING", "progress": 42.5,
 "current_stage": "transcoding", "error_message": null, "retry_count": 0,
 "segment_duration": 4, "metrics": null, "started_at": "…", "finished_at": null}
```
On `READY`, `metrics` holds measured timings, e.g.
`{"encode_seconds": 11.38, "total_seconds": 14.55, "encode_speed_x_realtime": 5.27, "segments": 60, …}`.
On `FAILED`, `error_message` contains the reason and, for FFmpeg failures, the stderr tail.

### `GET /jobs?status=&video_id=&limit=&offset=`

### `POST /jobs/{id}/retry` · `POST /jobs/{id}/cancel`
Retry is allowed from `FAILED` / `CANCELLED`; cancel from any active state. Anything else → `409`.

### `GET /jobs/{id}/events`
`text/event-stream`. Emits `event: progress` with the job JSON whenever it changes, `: keep-alive`
comments every 15 s, and `event: done` when the job reaches a terminal state.

```bash
curl -N localhost:8080/api/v1/jobs/<id>/events
```

## Network simulation (demo)

`GET /network/profile` → `{enabled, active, presets: [{id, label, kbps, latency_ms}]}`
`PUT /network/profile {"preset": "unthrottled" | "4g" | "3g" | "slow"}`

## Health

`GET /health` → `{"status": "ok"}` (liveness, also un-prefixed).
`GET /api/v1/ready` → `{"status": "ok", "checks": {"database": "ok", "redis": "ok", "storage": "ok"}}`,
or `503` with `"status": "degraded"` and the failing check.
