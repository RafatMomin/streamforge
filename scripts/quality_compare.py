#!/usr/bin/env python3
"""Build README images that compare the *same frame* across every rendition StreamForge produced.

Frames are pulled from the packaged HLS media playlists through the running stack (i.e. the real
outputs players receive), upscaled to 1920x1080 the way a full-screen player would, then:

  docs/images/quality-ladder.png   2x2 grid of full frames, labelled with rendition + bitrate
  docs/images/quality-zoom.png     side-by-side zoomed crops (where the difference is visible)
  docs/images/quality-zoom.gif     the zoomed crop cycling 360p -> 1080p

    python scripts/quality_compare.py --title "Sintel" --at 13 --crop 560,200,720,450
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.image as mpimg  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "docs" / "images"


def get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8080")
    ap.add_argument("--title", default="Sintel", help="substring of the video title")
    ap.add_argument("--at", type=float, default=13.0, help="timestamp in seconds")
    ap.add_argument("--crop", default="560,200,720,450", help="x,y,w,h on the 1920x1080 frame")
    args = ap.parse_args()
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"

    videos = get(f"{args.base}/api/v1/videos?status=READY&limit=100")["items"]
    video = next(v for v in videos if args.title.lower() in v["title"].lower())
    prefix = args.base + video["hls_url"].rsplit("/", 1)[0]
    rends = video["renditions"]  # sorted by height; media_{i}.m3u8 is rendition i
    x, y, w, h = (int(n) for n in args.crop.split(","))

    tmp = Path(tempfile.mkdtemp())
    frames, crops = [], []
    for i, r in enumerate(rends):
        full = tmp / f"full_{r['name']}.png"
        crop = tmp / f"crop_{r['name']}.png"
        subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", str(args.at), "-i",
                        f"{prefix}/media_{i}.m3u8", "-frames:v", "1",
                        "-vf", "scale=1920:1080:flags=bicubic", str(full)], check=True)  # fmt: skip
        subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(full),
                        "-vf", f"crop={w}:{h}:{x}:{y}", str(crop)], check=True)  # fmt: skip
        frames.append((r, full))
        crops.append((r, crop))

    def label(r: dict) -> str:
        return f"{r['name']}  ·  {r['width']}×{r['height']}  ·  {r['video_bitrate'] // 1000} kbps"

    IMAGES.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.family"] = "DejaVu Sans"

    # 2x2 full-frame grid
    fig, axes = plt.subplots(2, 2, figsize=(14, 8.2), facecolor="#0c0f15")
    for ax, (r, path) in zip(axes.flat, frames, strict=False):
        ax.imshow(mpimg.imread(path))
        ax.add_patch(plt.Rectangle((x, y), w, h, fill=False, ec="#2dd4bf", lw=1.5, ls="--"))
        ax.set_title(label(r), color="#e6ebf2", fontsize=12, pad=6)
        ax.axis("off")
    fig.suptitle(f"Same frame (t = {args.at:g}s), every rendition StreamForge produced",
                 color="#e6ebf2", fontsize=15, fontweight="bold")  # fmt: skip
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(IMAGES / "quality-ladder.png", dpi=90, facecolor=fig.get_facecolor())
    plt.close(fig)

    # zoomed crops side by side
    fig, axes = plt.subplots(1, len(crops), figsize=(4.2 * len(crops), 3.4), facecolor="#0c0f15")
    for ax, (r, path) in zip(axes, crops, strict=False):
        ax.imshow(mpimg.imread(path))
        ax.set_title(f"{r['name']} · {r['video_bitrate'] // 1000} kbps", color="#e6ebf2",
                     fontsize=12)  # fmt: skip
        ax.axis("off")
    fig.suptitle("Zoomed in: what the ABR ladder trades for bandwidth", color="#e6ebf2",
                 fontsize=14, fontweight="bold")  # fmt: skip
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    fig.savefig(IMAGES / "quality-zoom.png", dpi=100, facecolor=fig.get_facecolor())
    plt.close(fig)

    # animated crop: 360p -> 1080p with labels (rendered by matplotlib, assembled by ffmpeg)
    for n, (r, path) in enumerate(crops):
        fig, ax = plt.subplots(figsize=(7.2, 4.9), facecolor="#0c0f15")
        ax.imshow(mpimg.imread(path))
        ax.set_title(label(r), color="#2dd4bf", fontsize=14, fontweight="bold")
        ax.axis("off")
        fig.tight_layout()
        fig.savefig(tmp / f"anim_{n}.png", dpi=100, facecolor=fig.get_facecolor())
        plt.close(fig)
    subprocess.run([ffmpeg, "-v", "error", "-y", "-framerate", "0.8", "-i", str(tmp / "anim_%d.png"),
                    "-vf", "split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse",
                    "-loop", "0", str(IMAGES / "quality-zoom.gif")], check=True)  # fmt: skip

    for name in ("quality-ladder.png", "quality-zoom.png", "quality-zoom.gif"):
        p = IMAGES / name
        print(f"wrote docs/images/{name} ({p.stat().st_size / 1e3:.0f} kB)")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
