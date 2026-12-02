#!/usr/bin/env python3
"""Render ABR test timelines (docs/results/abr-*.json) into PNG charts in docs/images/.

    python scripts/plot_abr.py          # needs matplotlib (in backend dev deps)

Each chart has two panels sharing the time axis:
  top:    network cap (CDP throttle), player bandwidth estimate, bitrate of the rendition on screen
  bottom: rendition height on screen vs. rendition being downloaded, and buffer level
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs" / "results"
IMAGES = ROOT / "docs" / "images"

COLORS = {
    "network": "#94a3b8",
    "estimate": "#8b5cf6",
    "bitrate": "#0d9488",
    "shown": "#0d9488",
    "download": "#f59e0b",
    "buffer": "#0ea5e9",
    "stall": "#ef4444",
}


def plot(path: Path) -> Path:
    data = json.loads(path.read_text())
    s, samples, stalls = data["summary"], data["samples"], data["stalls"]
    t = [x["t"] for x in samples]

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(11, 6.4), sharex=True, gridspec_kw={"height_ratios": [1.15, 1]}
    )
    title = f"{s['protocol'].upper()} ({s['engine']}) under a stepped bandwidth profile"
    fig.suptitle(title, fontsize=13, fontweight="bold", x=0.01, ha="left")

    # ---- top: bandwidth and bitrate (log scale so 400 kbps and 20 Mbps both read clearly) ----
    ax1.step(t, [x["networkKbps"] for x in samples], where="post", color=COLORS["network"],
             lw=2, ls="--", label="Network cap (CDP)")  # fmt: skip
    ax1.plot(t, [max(x["estimateKbps"], 1) for x in samples], color=COLORS["estimate"], lw=1.3,
             alpha=0.85, label="Player bandwidth estimate")  # fmt: skip
    ax1.step(t, [max(x["bitrateKbps"], 1) for x in samples], where="post",
             color=COLORS["bitrate"], lw=2.2, label="Bitrate on screen")  # fmt: skip
    ax1.set_yscale("log")
    ax1.set_ylim(200, 40_000)
    ax1.set_yticks([400, 1_000, 1_500, 5_000, 20_000])
    ax1.set_yticklabels(["400k", "1M", "1.5M", "5M", "20M"])
    ax1.set_ylabel("bits/s")
    ax1.legend(loc="lower left", fontsize=8, ncol=3, frameon=False)

    # ---- bottom: rendition heights + buffer -------------------------------------------------
    ax2.step(t, [x["downloadHeight"] for x in samples], where="post", color=COLORS["download"],
             lw=1.6, ls=":", label="Rendition downloading (ABR decision)")  # fmt: skip
    ax2.step(t, [x["height"] for x in samples], where="post", color=COLORS["shown"], lw=2.2,
             label="Rendition on screen")  # fmt: skip
    ax2.set_yticks([360, 480, 720, 1080])
    ax2.set_yticklabels(["360p", "480p", "720p", "1080p"])
    ax2.set_ylim(250, 1180)
    ax2.set_xlabel("seconds")
    axb = ax2.twinx()
    axb.fill_between(t, [x["bufferSec"] for x in samples], color=COLORS["buffer"], alpha=0.15,
                     label="Buffer ahead (s)")  # fmt: skip
    axb.set_ylim(0, 40)
    axb.set_ylabel("buffer (s)", color=COLORS["buffer"])
    lines = ax2.get_legend_handles_labels()
    lines_b = axb.get_legend_handles_labels()
    ax2.legend(lines[0] + lines_b[0], lines[1] + lines_b[1], loc="lower right", fontsize=8,
               ncol=3, frameon=False)  # fmt: skip

    # ---- phase shading, stalls, annotations ------------------------------------------------
    phase_len = s["profile"][0]["seconds"]
    for i, p in enumerate(s["profile"]):
        for ax in (ax1, ax2):
            if i % 2:
                ax.axvspan(i * phase_len, (i + 1) * phase_len, color="#f1f5f9", zorder=0)
        ax1.text(i * phase_len + 1, 26_000, p["label"], fontsize=8, color="#475569")
    for st in stalls:
        for ax in (ax1, ax2):
            ax.axvspan(st["start"], st["start"] + st["duration"], color=COLORS["stall"], alpha=0.25)
    note = (
        f"switch-down decision {s['switch_down_decision_s']}s / on screen "
        f"{s['switch_down_rendered_s']}s after drop · recovery decision "
        f"{s['switch_up_decision_s']}s / on screen {s['switch_up_rendered_s']}s · "
        f"{s['stalls']} stall(s), {s['total_stall_seconds']}s total (red)"
    )
    fig.text(0.01, 0.005, note, fontsize=8.5, color="#334155")
    for ax in (ax1, ax2, axb):
        ax.spines["top"].set_visible(False)
    ax1.grid(axis="y", alpha=0.25)
    ax2.grid(axis="y", alpha=0.25)
    ax2.set_xlim(0, max(t))

    fig.tight_layout(rect=(0, 0.03, 1, 1))
    IMAGES.mkdir(parents=True, exist_ok=True)
    out = IMAGES / f"abr-{s['protocol']}.png"
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return out


def main() -> int:
    files = sorted(RESULTS.glob("abr-*.json"))
    if not files:
        print("no results in docs/results; run `make e2e` first")
        return 1
    for f in files:
        print("wrote", plot(f).relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
