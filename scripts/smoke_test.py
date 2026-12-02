#!/usr/bin/env python3
"""End-to-end smoke test against a running stack (stdlib only).

    python scripts/smoke_test.py samples/sample_1080p_60s.mp4

1. Presigned multipart upload straight to S3 storage (same path the browser uses for big files)
2. POST /jobs, then poll GET /jobs/{id} until READY (prints stage/progress)
3. Fetches master.m3u8, every media playlist, manifest.mpd and a few segments through the
   /media proxy and checks content types, renditions and segment alignment
4. Writes timings + checks to results/smoke_<video>.json
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def http(method: str, url: str, body: bytes | None = None, headers: dict[str, str] | None = None):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=300) as resp:
        return resp.status, dict(resp.headers), resp.read()


def api(base: str, method: str, path: str, payload: Any = None) -> Any:
    body = json.dumps(payload).encode() if payload is not None else None
    _, _, data = http(method, f"{base}/api/v1{path}", body, {"Content-Type": "application/json"})
    return json.loads(data) if data else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", type=Path)
    ap.add_argument("--base", default="http://localhost:8080")
    ap.add_argument("--title", default=None)
    ap.add_argument("--timeout", type=int, default=1800)
    args = ap.parse_args()
    base = args.base.rstrip("/")
    size = args.file.stat().st_size
    result: dict[str, Any] = {"file": args.file.name, "size_bytes": size}

    # ---- 1. presigned multipart upload ------------------------------------------------
    t0 = time.monotonic()
    presign = api(base, "POST", "/videos/upload/presign", {
        "filename": args.file.name, "content_type": "video/mp4", "size_bytes": size,
        "title": args.title or args.file.stem,
    })  # fmt: skip
    part_size = presign["part_size"]

    def put_part(part: dict[str, Any]) -> dict[str, Any]:
        with args.file.open("rb") as f:
            f.seek((part["part_number"] - 1) * part_size)
            chunk = f.read(part_size)
        _, headers, _ = http("PUT", part["url"], chunk)
        return {"part_number": part["part_number"], "etag": headers["ETag"]}

    with cf.ThreadPoolExecutor(4) as pool:
        parts = list(pool.map(put_part, presign["parts"]))
    video = api(base, "POST", "/videos/upload/complete", {"video_id": presign["video_id"], "parts": parts})
    result["upload_seconds"] = round(time.monotonic() - t0, 2)
    result["upload_parts"] = len(parts)
    print(f"uploaded {size / 1e6:.1f} MB in {result['upload_seconds']}s ({len(parts)} parts)")

    # ---- 2. job ------------------------------------------------------------------------
    job = api(base, "POST", "/jobs", {"video_id": video["id"]})
    t_job = time.monotonic()
    last = None
    while True:
        job = api(base, "GET", f"/jobs/{job['id']}")
        line = f"  {job['status']:<12} {job['progress']:5.1f}%"
        if line != last:
            print(line)
            last = line
        if job["status"] in ("READY", "FAILED", "CANCELLED"):
            break
        if time.monotonic() - t_job > args.timeout:
            print("timed out", file=sys.stderr)
            return 1
        time.sleep(1)
    if job["status"] != "READY":
        print(f"job {job['status']}: {job['error_message']}", file=sys.stderr)
        return 1
    result["job_wall_seconds"] = round(time.monotonic() - t_job, 2)
    result["job_metrics"] = job["metrics"]

    # ---- 3. verify outputs -------------------------------------------------------------
    video = api(base, "GET", f"/videos/{video['id']}")
    checks: dict[str, Any] = {}
    _, h, master = http("GET", base + video["hls_url"])
    checks["hls_master_content_type"] = h.get("Content-Type")
    master_txt = master.decode()
    variants = re.findall(r"RESOLUTION=(\d+x\d+)", master_txt)
    checks["hls_variants"] = variants
    playlists = [ln for ln in master_txt.splitlines() if ln.endswith(".m3u8")]
    playlists += re.findall(r'URI="([^"]+\.m3u8)"', master_txt)
    prefix = video["hls_url"].rsplit("/", 1)[0]
    extinf: dict[str, list[str]] = {}
    for pl in playlists:
        _, _, body = http("GET", f"{base}{prefix}/{pl}")
        extinf[pl] = [ln for ln in body.decode().splitlines() if ln.startswith("#EXTINF")]
    video_pls = [ln for ln in master_txt.splitlines() if ln.endswith(".m3u8")]
    checks["hls_segments_per_variant"] = {p: len(extinf[p]) for p in video_pls}
    checks["keyframes_aligned"] = len({tuple(extinf[p]) for p in video_pls}) == 1

    _, h, mpd = http("GET", base + video["dash_url"])
    checks["dash_content_type"] = h.get("Content-Type")
    ns = {"d": "urn:mpeg:dash:schema:mpd:2011"}
    root = ET.fromstring(mpd)
    checks["dash_type"] = root.get("type")
    checks["dash_video_heights"] = sorted(
        int(r.get("height")) for r in root.iterfind(".//d:Representation[@height]", ns)
    )
    _, h, seg = http("GET", f"{base}{prefix}/chunk-0-00001.m4s")
    checks["segment_content_type"] = h.get("Content-Type")
    checks["segment_cache_control"] = h.get("Cache-Control")
    try:
        http("GET", f"{base}/media/streamforge/uploads/{video['id']}/{args.file.name}")
        checks["raw_upload_public"] = True
    except urllib.error.HTTPError as e:
        checks["raw_upload_public"] = False
        checks["raw_upload_status"] = e.code
    result["checks"] = checks
    result["video_id"] = video["id"]
    result["renditions"] = [
        {k: r[k] for k in ("name", "width", "height", "video_bitrate", "segment_count")}
        for r in video["renditions"]
    ]

    out = Path("results") / f"smoke_{args.file.stem}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    ok = (
        checks["keyframes_aligned"]
        and checks["dash_type"] == "static"
        and not checks["raw_upload_public"]
        and len(variants) == len(checks["dash_video_heights"])
    )
    print(f"\nwatch: {base}/watch/{video['id']}\nSMOKE {'PASSED' if ok else 'FAILED'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
