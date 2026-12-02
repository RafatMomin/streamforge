"""ffprobe wrapper that turns raw JSON into a typed MediaInfo (or a clear ProbeError)."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from typing import Any


class ProbeError(Exception):
    """The input is not usable media. Never retried."""


@dataclass(frozen=True, slots=True)
class MediaInfo:
    duration: float
    width: int
    height: int
    fps: float
    video_codec: str
    has_audio: bool
    audio_codec: str | None
    format_name: str


def _parse_rate(rate: str | None) -> float:
    if not rate or rate in {"0/0", "0"}:
        return 0.0
    try:
        return float(Fraction(rate))
    except (ValueError, ZeroDivisionError):
        return 0.0


def parse_probe_output(data: dict[str, Any]) -> MediaInfo:
    streams: list[dict[str, Any]] = data.get("streams") or []
    fmt: dict[str, Any] = data.get("format") or {}
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")
        ),
        None,
    )
    if video is None:
        raise ProbeError("No video stream found in the uploaded file")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    if width <= 0 or height <= 0:
        raise ProbeError("Video stream has invalid dimensions")

    # Respect display rotation (phones store portrait video as rotated landscape).
    rotation = 0
    for side in video.get("side_data_list") or []:
        if "rotation" in side:
            rotation = abs(int(side["rotation"]))
    if rotation in (90, 270):
        width, height = height, width

    duration = float(fmt.get("duration") or video.get("duration") or 0)
    if duration <= 0:
        raise ProbeError("Could not determine media duration (file may be truncated or corrupt)")

    fps = _parse_rate(video.get("avg_frame_rate")) or _parse_rate(video.get("r_frame_rate"))
    return MediaInfo(
        duration=duration,
        width=width,
        height=height,
        fps=round(fps, 3),
        video_codec=str(video.get("codec_name", "unknown")),
        has_audio=audio is not None,
        audio_codec=str(audio.get("codec_name")) if audio else None,
        format_name=str(fmt.get("format_name", "unknown")),
    )


def probe(path: str, ffprobe_binary: str = "ffprobe", timeout: float = 60) -> MediaInfo:
    cmd = [
        ffprobe_binary,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        path,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ProbeError("ffprobe timed out reading the file") from exc
    if proc.returncode != 0:
        last = ((proc.stderr or "").strip().splitlines()[-1:] or ["unknown error"])[0]
        # Don't leak worker temp paths into user-facing errors.
        last = last.replace(f"{path}: ", "").replace(path, "<input>")
        raise ProbeError(f"ffprobe could not read the file: {last}")
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise ProbeError("ffprobe returned invalid output") from exc
    return parse_probe_output(data)
