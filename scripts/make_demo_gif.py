#!/usr/bin/env python3
"""Turn the Playwright demo recording into docs/images/demo.gif.

    cd tests/e2e && PW_VIDEO=1 npx playwright test demo.spec.ts && cd ../..
    python scripts/make_demo_gif.py
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, default=None, help="webm (default: newest demo recording)")
    ap.add_argument("--out", type=Path, default=ROOT / "docs/images/demo.gif")
    ap.add_argument("--speed", type=float, default=6.0, help="playback speed-up")
    ap.add_argument("--width", type=int, default=720)
    ap.add_argument("--fps", type=int, default=6)
    args = ap.parse_args()

    src = args.src or max(
        (ROOT / "tests/e2e/test-results").glob("demo-*/video.webm"), key=lambda p: p.stat().st_mtime
    )
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    vf = (
        f"setpts=PTS/{args.speed},fps={args.fps},scale={args.width}:-1:flags=lanczos,"
        "split[a][b];[a]palettegen=max_colors=64:stats_mode=diff[p];"
        "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
    )
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(src), "-vf", vf, str(args.out)],
                   check=True)  # fmt: skip
    print(f"wrote {args.out.relative_to(ROOT)} ({args.out.stat().st_size / 1e6:.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
