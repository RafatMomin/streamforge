import pytest

from app.services.ladder import (
    DEFAULT_LADDER,
    LadderError,
    output_dimensions,
    select_renditions,
)


def names(rungs):
    return [r.name for r in rungs]


def test_ladder_matches_spec():
    spec = {
        "360p": (640, 360, 800, 856, 1200, 96),
        "480p": (854, 480, 1400, 1498, 2100, 128),
        "720p": (1280, 720, 2800, 2996, 4200, 128),
        "1080p": (1920, 1080, 5000, 5350, 7500, 192),
    }
    for rung in DEFAULT_LADDER:
        assert spec[rung.name] == (
            rung.width,
            rung.height,
            rung.video_bitrate_k,
            rung.maxrate_k,
            rung.bufsize_k,
            rung.audio_bitrate_k,
        )


@pytest.mark.parametrize(
    ("w", "h", "expected"),
    [
        (1920, 1080, ["360p", "480p", "720p", "1080p"]),
        (3840, 2160, ["360p", "480p", "720p", "1080p"]),
        (1280, 720, ["360p", "480p", "720p"]),
        (854, 480, ["360p", "480p"]),
        (640, 360, ["360p"]),
        (1440, 1080, ["360p", "480p", "720p"]),  # 4:3 1080 is too narrow for a 1920 rung
    ],
)
def test_never_upscales(w, h, expected):
    assert names(select_renditions(w, h)) == expected


def test_tiny_source_still_gets_one_rendition():
    assert names(select_renditions(320, 240)) == ["360p"]


def test_portrait_source_uses_short_side():
    assert names(select_renditions(1080, 1920)) == ["360p", "480p", "720p", "1080p"]
    rung = DEFAULT_LADDER[2]
    assert output_dimensions(rung, 1080, 1920) == (720, 1280)
    assert output_dimensions(rung, 1920, 1080) == (1280, 720)


def test_requested_subset_is_respected_and_sorted():
    assert names(select_renditions(1920, 1080, ["1080p", "360p"])) == ["360p", "1080p"]


def test_requested_subset_still_never_upscales():
    assert names(select_renditions(1280, 720, ["480p", "1080p"])) == ["480p"]


def test_unknown_rendition_rejected():
    with pytest.raises(LadderError, match="4k"):
        select_renditions(1920, 1080, ["4k"])


@pytest.mark.parametrize(("w", "h"), [(0, 1080), (1920, 0), (-1, -1)])
def test_invalid_dimensions_rejected(w, h):
    with pytest.raises(LadderError):
        select_renditions(w, h)
