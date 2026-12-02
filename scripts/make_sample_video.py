#!/usr/bin/env python3
"""Generate a reproducible 1080p test video with FFmpeg (testsrc2 + sine tone).

    python scripts/make_sample_video.py                    # samples/sample_1080p_60s.mp4
    python scripts/make_sample_video.py --duration 180 --out samples/abr_1080p_180s.mp4

No binaries are committed to the repo; run this instead.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--duration", type=int, default=60, help="seconds (default 60)")
    p.add_argument("--size", default="1920x1080")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--out", type=Path, default=None)
    args = p.parse_args()

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ffmpeg not found on PATH", file=sys.stderr)
        return 1
    height = args.size.split("x")[1]
    out = args.out or Path("samples") / f"sample_{height}p_{args.duration}s.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)

    # testsrc2 has lots of motion and fine detail, so bitrate differences between renditions
    # are actually visible. A timestamp overlay makes quality switches easy to spot.
    video = f"testsrc2=size={args.size}:rate={args.fps}"
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", video,
        "-f", "lavfi", "-i", "sine=frequency=440:beep_factor=4:sample_rate=48000",
        "-t", str(args.duration),
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(out),
    ]  # fmt: skip
    subprocess.run(cmd, check=True)
    print(f"wrote {out} ({out.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
