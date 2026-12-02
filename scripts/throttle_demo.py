#!/usr/bin/env python3
"""Step the running stack's media path through a bandwidth profile via Toxiproxy (stdlib only).

Open a video at http://localhost:8080/watch/<id> with "Stats for nerds" visible, then run:

    python scripts/throttle_demo.py                 # 20 Mbps -> 1.5 Mbps -> 400 kbps -> 20 Mbps
    python scripts/throttle_demo.py --phase 20      # 20 s per phase
    python scripts/throttle_demo.py --measure       # also measure real throughput per phase

It talks to the Toxiproxy admin API directly (port 8474) and always restores the unthrottled
state on exit, including Ctrl+C. The UI's "Network simulation" panel uses the same mechanism via
PUT /api/v1/network/profile.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request

PROFILE = [("20 Mbps", 20_000), ("1.5 Mbps", 1_500), ("400 kbps", 400), ("20 Mbps", 20_000)]
TOXIC = "sf_bandwidth"


def call(api: str, method: str, path: str, body: dict[str, object] | None = None) -> int:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        api + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code


def set_rate(api: str, proxy: str, kbps: int | None) -> None:
    call(api, "DELETE", f"/proxies/{proxy}/toxics/{TOXIC}")
    if kbps is not None:
        status = call(api, "POST", f"/proxies/{proxy}/toxics", {
            "name": TOXIC, "type": "bandwidth", "stream": "downstream",
            "attributes": {"rate": max(1, round(kbps / 8))},  # KB/s
        })  # fmt: skip
        if status >= 300:
            raise SystemExit(f"Toxiproxy rejected the toxic (HTTP {status})")


def measure(url: str, seconds: float = 6.0) -> float:
    """Download repeatedly for a few seconds and return the achieved throughput in kbps."""
    total, start = 0, time.monotonic()
    while time.monotonic() - start < seconds:
        req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            while chunk := resp.read(64 * 1024):
                total += len(chunk)
                if time.monotonic() - start >= seconds:
                    break
    return total * 8 / 1000 / (time.monotonic() - start)


def first_segment_url(base: str) -> str:
    with urllib.request.urlopen(f"{base}/api/v1/videos?status=READY&limit=1", timeout=10) as r:
        items = json.load(r)["items"]
    if not items:
        raise SystemExit("No READY video to measure against")
    prefix = items[0]["hls_url"].rsplit("/", 1)[0]
    return f"{base}{prefix}/chunk-{len(items[0]['renditions']) - 1}-00002.m4s"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--toxiproxy", default="http://localhost:8474")
    ap.add_argument("--proxy", default="media")
    ap.add_argument("--base", default="http://localhost:8080")
    ap.add_argument("--phase", type=float, default=30.0, help="seconds per phase")
    ap.add_argument("--measure", action="store_true", help="measure throughput in each phase")
    args = ap.parse_args()

    if call(args.toxiproxy, "GET", f"/proxies/{args.proxy}") != 200:
        raise SystemExit(f"Toxiproxy proxy '{args.proxy}' not reachable at {args.toxiproxy}")
    seg = first_segment_url(args.base) if args.measure else None
    try:
        for label, kbps in PROFILE:
            set_rate(args.toxiproxy, args.proxy, kbps)
            line = f"[{time.strftime('%H:%M:%S')}] media path capped at {label}"
            if seg:
                got = measure(seg, min(args.phase, 8.0))
                line += f"  (measured {got:,.0f} kbps through nginx)"
                time.sleep(max(0.0, args.phase - 8.0))
            else:
                time.sleep(args.phase)
            print(line, flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        set_rate(args.toxiproxy, args.proxy, None)
        print("restored: unthrottled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
