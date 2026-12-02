"""FFmpeg command construction and execution.

Single decode pass: the source is decoded once and fanned out with ``split`` into one scaled
branch per rendition. Every branch uses the same fixed GOP (``fps * segment_duration``) with
scene-cut detection disabled and forced keyframes on segment boundaries, so every rendition has
an IDR frame at exactly the same timestamps. That is what lets a player switch quality at any
segment boundary without a glitch.

The DASH muxer writes fragmented-MP4 (CMAF-style) segments and, with ``-hls_playlist 1``, HLS
media playlists that reference the *same* segment files, so one encode serves both protocols.
"""

from __future__ import annotations

import math
import os
import signal
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePath

from app.services.ladder import LadderRung, output_dimensions

# How often (seconds) run_ffmpeg polls should_cancel while encoding.
CANCEL_CHECK_INTERVAL = 2.0


class FFmpegError(Exception):
    def __init__(self, message: str, stderr_tail: str = "") -> None:
        super().__init__(message)
        self.stderr_tail = stderr_tail


class FFmpegCancelled(Exception):
    pass


@dataclass(frozen=True, slots=True)
class EncodeSpec:
    input_path: str
    output_dir: str
    rungs: list[LadderRung]
    source_width: int
    source_height: int
    fps: float
    has_audio: bool
    segment_duration: int = 4
    preset: str = "veryfast"
    threads: int = 0
    manifest_name: str = "manifest.mpd"


def gop_size(fps: float, segment_duration: int) -> int:
    """Frames per GOP so that each segment starts on a keyframe."""
    effective_fps = fps if fps > 0 else 30.0
    return max(1, round(effective_fps * segment_duration))


def build_filter_complex(spec: EncodeSpec) -> str:
    n = len(spec.rungs)
    # DASH requires one display aspect ratio per adaptation set. 854x480 is not exactly 16:9
    # (427:240), so every rung is stamped with the DAR of the first rung (a true 16:9 box).
    # For 854x480 that means a sample aspect ratio of 1280:1281, which is visually identical.
    dar_w, dar_h = output_dimensions(spec.rungs[0], spec.source_width, spec.source_height)
    parts = [f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n))]
    for i, rung in enumerate(spec.rungs):
        w, h = output_dimensions(rung, spec.source_width, spec.source_height)
        parts.append(
            f"[s{i}]scale=w={w}:h={h}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setdar={dar_w}/{dar_h},format=yuv420p[v{i}]"
        )
    return ";".join(parts)


def build_encode_command(spec: EncodeSpec, ffmpeg_binary: str = "ffmpeg") -> list[str]:
    if not spec.rungs:
        raise ValueError("At least one rendition is required")
    gop = gop_size(spec.fps, spec.segment_duration)
    cmd: list[str] = [
        ffmpeg_binary,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-progress",
        "pipe:1",
        "-nostats",
        "-i",
        spec.input_path,
        "-filter_complex",
        build_filter_complex(spec),
    ]
    for i in range(len(spec.rungs)):
        cmd += ["-map", f"[v{i}]"]
    if spec.has_audio:
        for _ in spec.rungs:
            cmd += ["-map", "0:a:0"]

    cmd += [
        "-c:v",
        "libx264",
        "-preset",
        spec.preset,
        "-profile:v",
        "high",
        "-threads",
        str(spec.threads),
        # Keyframe alignment across renditions:
        "-g",
        str(gop),
        "-keyint_min",
        str(gop),
        "-sc_threshold",
        "0",
        "-force_key_frames",
        f"expr:gte(t,n_forced*{spec.segment_duration})",
    ]
    for i, rung in enumerate(spec.rungs):
        cmd += [
            f"-b:v:{i}",
            f"{rung.video_bitrate_k}k",
            f"-maxrate:v:{i}",
            f"{rung.maxrate_k}k",
            f"-bufsize:v:{i}",
            f"{rung.bufsize_k}k",
        ]
    if spec.has_audio:
        cmd += ["-c:a", "aac", "-ac", "2", "-ar", "48000"]
        for i, rung in enumerate(spec.rungs):
            cmd += [f"-b:a:{i}", f"{rung.audio_bitrate_k}k"]

    adaptation_sets = "id=0,streams=v id=1,streams=a" if spec.has_audio else "id=0,streams=v"
    cmd += [
        "-f",
        "dash",
        "-seg_duration",
        str(spec.segment_duration),
        "-use_template",
        "1",
        "-use_timeline",
        "1",
        "-hls_playlist",
        "1",
        "-adaptation_sets",
        adaptation_sets,
        "-init_seg_name",
        "init-$RepresentationID$.m4s",
        "-media_seg_name",
        "chunk-$RepresentationID$-$Number%05d$.m4s",
        # The DASH muxer derives the segment directory by splitting on "/" only, so a Windows
        # path with backslashes would scatter segments into the CWD. POSIX form works everywhere.
        PurePath(spec.output_dir, spec.manifest_name).as_posix(),
    ]
    return cmd


def build_thumbnail_command(
    input_path: str, output_path: str, at_seconds: float, width: int, ffmpeg_binary: str = "ffmpeg"
) -> list[str]:
    return [
        ffmpeg_binary,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-ss",
        f"{at_seconds:.3f}",
        "-i",
        input_path,
        "-frames:v",
        "1",
        "-vf",
        f"scale={width}:-2",
        "-q:v",
        "3",
        output_path,
    ]


def build_sprite_command(
    input_path: str,
    output_path: str,
    duration: float,
    columns: int = 10,
    rows: int = 10,
    tile_width: int = 160,
    ffmpeg_binary: str = "ffmpeg",
) -> list[str]:
    """A contact sheet of ``columns * rows`` evenly spaced frames for scrub previews."""
    count = columns * rows
    interval = max(duration / count, 0.1)
    return [
        ffmpeg_binary,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-i",
        input_path,
        "-vf",
        f"fps=1/{interval:.4f},scale={tile_width}:-2,tile={columns}x{rows}",
        "-frames:v",
        "1",
        "-q:v",
        "5",
        output_path,
    ]


# --------------------------------------------------------------------------- progress


@dataclass
class ProgressParser:
    """Incrementally parses ``-progress pipe:1`` key=value blocks."""

    duration: float
    current: dict[str, str] = field(default_factory=dict)

    def feed(self, line: str) -> float | None:
        """Feed one line. Returns a 0-100 percentage when a block completes."""
        line = line.strip()
        if "=" not in line:
            return None
        key, _, value = line.partition("=")
        self.current[key] = value
        if key != "progress":
            return None
        pct = 100.0 if value == "end" else self.percent()
        self.current = {}
        return pct

    def percent(self) -> float:
        out_us = self.current.get("out_time_us") or self.current.get("out_time_ms")
        if out_us is None or self.duration <= 0:
            return 0.0
        try:
            seconds = int(out_us) / 1_000_000
        except ValueError:
            return 0.0
        return max(0.0, min(100.0, seconds / self.duration * 100))


def run_ffmpeg(
    cmd: list[str],
    *,
    duration: float = 0.0,
    timeout: float | None = None,
    on_progress: Callable[[float], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    stderr_lines: int = 40,
) -> float:
    """Run FFmpeg, streaming progress. Returns wall-clock seconds. Raises on failure."""
    start = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    tail: deque[str] = deque(maxlen=stderr_lines)

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            tail.append(line.rstrip())

    reader = threading.Thread(target=_drain_stderr, daemon=True)
    reader.start()

    parser = ProgressParser(duration)
    cancelled = False
    timed_out = False
    last_cancel_check = 0.0
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            pct = parser.feed(line)
            if pct is not None and on_progress is not None:
                on_progress(pct)
            now = time.monotonic()
            if timeout is not None and now - start > timeout:
                timed_out = True
                break
            if should_cancel is not None and now - last_cancel_check >= CANCEL_CHECK_INTERVAL:
                last_cancel_check = now
                if should_cancel():
                    cancelled = True
                    break
    finally:
        if proc.poll() is None:
            _terminate(proc)
        proc.wait()
        reader.join(timeout=5)

    elapsed = time.monotonic() - start
    if cancelled:
        raise FFmpegCancelled("Encoding cancelled")
    if timed_out:
        raise FFmpegError(f"FFmpeg timed out after {math.ceil(elapsed)}s", "\n".join(tail))
    if proc.returncode != 0:
        raise FFmpegError(f"FFmpeg exited with code {proc.returncode}", "\n".join(tail))
    return elapsed


def _terminate(proc: subprocess.Popen[str]) -> None:
    try:
        if os.name == "nt":
            proc.terminate()
        else:
            proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
