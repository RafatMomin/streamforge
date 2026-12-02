"""The H.264/AAC encoding ladder and rendition selection (never upscale)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LadderRung:
    name: str
    width: int
    height: int
    video_bitrate_k: int
    maxrate_k: int
    bufsize_k: int
    audio_bitrate_k: int

    @property
    def video_bitrate(self) -> int:
        return self.video_bitrate_k * 1000

    @property
    def audio_bitrate(self) -> int:
        return self.audio_bitrate_k * 1000


DEFAULT_LADDER: tuple[LadderRung, ...] = (
    LadderRung("360p", 640, 360, 800, 856, 1200, 96),
    LadderRung("480p", 854, 480, 1400, 1498, 2100, 128),
    LadderRung("720p", 1280, 720, 2800, 2996, 4200, 128),
    LadderRung("1080p", 1920, 1080, 5000, 5350, 7500, 192),
)

LADDER_BY_NAME: dict[str, LadderRung] = {r.name: r for r in DEFAULT_LADDER}


class LadderError(ValueError):
    pass


def select_renditions(
    source_width: int,
    source_height: int,
    requested: list[str] | None = None,
    ladder: tuple[LadderRung, ...] = DEFAULT_LADDER,
) -> list[LadderRung]:
    """Pick the rungs to encode for a source.

    A rung is kept when it fits inside the source in *both* dimensions, comparing the short
    side to the short side so portrait sources behave like landscape ones. If the source is
    smaller than every rung, the lowest rung is still produced (scaled down to fit, never up)
    so every video gets at least one playable rendition.
    """
    if source_width <= 0 or source_height <= 0:
        raise LadderError("Source dimensions must be positive")

    if requested:
        unknown = [n for n in requested if n not in LADDER_BY_NAME]
        if unknown:
            raise LadderError(f"Unknown renditions: {', '.join(unknown)}")
        candidates = [r for r in ladder if r.name in set(requested)]
    else:
        candidates = list(ladder)

    src_long, src_short = max(source_width, source_height), min(source_width, source_height)
    selected = [r for r in candidates if r.height <= src_short and r.width <= src_long]
    if not selected:
        selected = [min(candidates, key=lambda r: r.height)]
    return sorted(selected, key=lambda r: r.height)


def output_dimensions(rung: LadderRung, source_width: int, source_height: int) -> tuple[int, int]:
    """Frame size for a rung. Portrait sources swap the box so they are not letterboxed sideways."""
    if source_height > source_width:
        return rung.height, rung.width
    return rung.width, rung.height
