"""Post-processing of FFmpeg's packager output.

FFmpeg's DASH muxer emits an HLS master where *all* audio representations share one group, so
every video variant would play the same (default) audio bitrate. We rewrite the master so each
video variant is paired with its own audio rendition (its own ``GROUP-ID``), matching the ladder.
Media playlists are tidied for VOD (no wall-clock ``PROGRAM-DATE-TIME``, explicit VOD type).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from app.services.ladder import LadderRung, output_dimensions

_CODECS_RE = re.compile(r'CODECS="([^"]+)"')


@dataclass(frozen=True, slots=True)
class PackagedRendition:
    rung: LadderRung
    width: int
    height: int
    video_playlist: str
    audio_playlist: str | None
    segment_count: int


def _codecs_by_playlist(master_text: str) -> dict[str, str]:
    codecs: dict[str, str] = {}
    lines = master_text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF") and i + 1 < len(lines):
            m = _CODECS_RE.search(line)
            if m:
                codecs[lines[i + 1].strip()] = m.group(1)
    return codecs


def count_segments(output_dir: Path, representation_id: int) -> int:
    return len(list(output_dir.glob(f"chunk-{representation_id}-*.m4s")))


def describe_outputs(
    output_dir: Path,
    rungs: list[LadderRung],
    source_width: int,
    source_height: int,
    has_audio: bool,
) -> list[PackagedRendition]:
    """Map FFmpeg representation ids back to ladder rungs.

    Video streams are mapped first (ids 0..n-1), then one audio stream per rung (ids n..2n-1).
    """
    n = len(rungs)
    result = []
    for i, rung in enumerate(rungs):
        w, h = output_dimensions(rung, source_width, source_height)
        result.append(
            PackagedRendition(
                rung=rung,
                width=w,
                height=h,
                video_playlist=f"media_{i}.m3u8",
                audio_playlist=f"media_{n + i}.m3u8" if has_audio else None,
                segment_count=count_segments(output_dir, i),
            )
        )
    return result


def build_master_playlist(renditions: list[PackagedRendition], original_master: str) -> str:
    codecs = _codecs_by_playlist(original_master)
    out = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS", ""]
    for r in renditions:
        if r.audio_playlist:
            out.append(
                f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud-{r.rung.name}",NAME="{r.rung.name} audio",'
                f'LANGUAGE="und",DEFAULT=YES,AUTOSELECT=YES,CHANNELS="2",URI="{r.audio_playlist}"'
            )
    if any(r.audio_playlist for r in renditions):
        out.append("")
    for r in renditions:
        peak = r.rung.maxrate_k * 1000 + (r.rung.audio_bitrate if r.audio_playlist else 0)
        avg = r.rung.video_bitrate + (r.rung.audio_bitrate if r.audio_playlist else 0)
        attrs = [
            f"BANDWIDTH={peak}",
            f"AVERAGE-BANDWIDTH={avg}",
            f"RESOLUTION={r.width}x{r.height}",
        ]
        codec = codecs.get(r.video_playlist)
        if codec:
            attrs.append(f'CODECS="{codec}"')
        if r.audio_playlist:
            attrs.append(f'AUDIO="aud-{r.rung.name}"')
        attrs.append(f'NAME="{r.rung.name}"')
        out.append("#EXT-X-STREAM-INF:" + ",".join(attrs))
        out.append(r.video_playlist)
    return "\n".join(out) + "\n"


def tidy_media_playlist(text: str) -> str:
    lines = [ln for ln in text.splitlines() if not ln.startswith("#EXT-X-PROGRAM-DATE-TIME")]
    if not any(ln.startswith("#EXT-X-PLAYLIST-TYPE") for ln in lines):
        lines.insert(1, "#EXT-X-PLAYLIST-TYPE:VOD")
    if not any(ln.startswith("#EXT-X-INDEPENDENT-SEGMENTS") for ln in lines):
        lines.insert(2, "#EXT-X-INDEPENDENT-SEGMENTS")
    return "\n".join(lines) + "\n"


def finalize_package(
    output_dir: Path,
    rungs: list[LadderRung],
    source_width: int,
    source_height: int,
    has_audio: bool,
) -> list[PackagedRendition]:
    master = output_dir / "master.m3u8"
    mpd = output_dir / "manifest.mpd"
    if not mpd.exists() or not master.exists():
        raise FileNotFoundError("Packager did not produce manifest.mpd and master.m3u8")

    renditions = describe_outputs(output_dir, rungs, source_width, source_height, has_audio)
    for r in renditions:
        if r.segment_count == 0:
            raise FileNotFoundError(f"No segments produced for {r.rung.name}")

    master.write_text(
        build_master_playlist(renditions, master.read_text(encoding="utf-8")), encoding="utf-8"
    )
    for playlist in output_dir.glob("media_*.m3u8"):
        playlist.write_text(
            tidy_media_playlist(playlist.read_text(encoding="utf-8")), encoding="utf-8"
        )
    return renditions
