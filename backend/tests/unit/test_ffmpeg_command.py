import pytest

from app.services.ffmpeg import (
    EncodeSpec,
    ProgressParser,
    build_encode_command,
    build_filter_complex,
    build_sprite_command,
    build_thumbnail_command,
    gop_size,
)
from app.services.ladder import select_renditions


def spec(**overrides):
    base = dict(
        input_path="in.mp4",
        output_dir="out",
        rungs=select_renditions(1920, 1080),
        source_width=1920,
        source_height=1080,
        fps=30.0,
        has_audio=True,
        segment_duration=4,
    )
    base.update(overrides)
    return EncodeSpec(**base)


def arg_after(cmd, flag):
    return cmd[cmd.index(flag) + 1]


@pytest.mark.parametrize(
    ("fps", "seg", "expected"),
    [(30, 4, 120), (25, 4, 100), (29.97, 4, 120), (60, 2, 120), (24, 6, 144), (0, 4, 120)],
)
def test_gop_matches_segment_length(fps, seg, expected):
    assert gop_size(fps, seg) == expected


def test_single_decode_pass_with_split():
    fc = build_filter_complex(spec())
    assert fc.startswith("[0:v]split=4[s0][s1][s2][s3]")
    for i, dims in enumerate(["640:h=360", "854:h=480", "1280:h=720", "1920:h=1080"]):
        assert f"[s{i}]scale=w={dims}" in fc
        assert f"[v{i}]" in fc
    assert "force_original_aspect_ratio=decrease" in fc
    assert "pad=" in fc
    # Same display aspect ratio on every branch (DASH requirement; 854x480 is not exactly 16:9).
    assert fc.count("setdar=640/360") == 4


def test_keyframes_are_aligned_across_renditions():
    cmd = build_encode_command(spec())
    assert arg_after(cmd, "-g") == "120"
    assert arg_after(cmd, "-keyint_min") == "120"
    assert arg_after(cmd, "-sc_threshold") == "0"
    assert arg_after(cmd, "-force_key_frames") == "expr:gte(t,n_forced*4)"
    # One set of GOP flags shared by every output stream (not per-stream), so they cannot drift.
    assert cmd.count("-g") == 1


def test_per_rendition_bitrates():
    cmd = build_encode_command(spec())
    expected = [
        ("800k", "856k", "1200k"),
        ("1400k", "1498k", "2100k"),
        ("2800k", "2996k", "4200k"),
        ("5000k", "5350k", "7500k"),
    ]
    for i, (b, m, buf) in enumerate(expected):
        assert arg_after(cmd, f"-b:v:{i}") == b
        assert arg_after(cmd, f"-maxrate:v:{i}") == m
        assert arg_after(cmd, f"-bufsize:v:{i}") == buf
    for i, a in enumerate(["96k", "128k", "128k", "192k"]):
        assert arg_after(cmd, f"-b:a:{i}") == a


def test_maps_one_audio_per_rendition():
    cmd = build_encode_command(spec())
    maps = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-map"]
    assert maps == ["[v0]", "[v1]", "[v2]", "[v3]", "0:a:0", "0:a:0", "0:a:0", "0:a:0"]


def test_no_audio_source_has_no_audio_args():
    cmd = build_encode_command(spec(has_audio=False))
    assert "0:a:0" not in cmd
    assert "-c:a" not in cmd
    assert arg_after(cmd, "-adaptation_sets") == "id=0,streams=v"


def test_dash_muxer_also_writes_hls():
    cmd = build_encode_command(spec(segment_duration=6))
    assert arg_after(cmd, "-f") == "dash"
    assert arg_after(cmd, "-seg_duration") == "6"
    assert arg_after(cmd, "-hls_playlist") == "1"
    assert arg_after(cmd, "-adaptation_sets") == "id=0,streams=v id=1,streams=a"
    assert cmd[-1].replace("\\", "/") == "out/manifest.mpd"
    assert arg_after(cmd, "-progress") == "pipe:1"


def test_preset_and_binary_are_configurable():
    cmd = build_encode_command(spec(preset="slow"), ffmpeg_binary="/opt/ffmpeg")
    assert cmd[0] == "/opt/ffmpeg"
    assert arg_after(cmd, "-preset") == "slow"


def test_requires_at_least_one_rendition():
    with pytest.raises(ValueError):
        build_encode_command(spec(rungs=[]))


def test_image_commands():
    thumb = build_thumbnail_command("in.mp4", "t.jpg", 6.0, 480)
    assert arg_after(thumb, "-ss") == "6.000"
    assert arg_after(thumb, "-vf") == "scale=480:-2"
    sprite = build_sprite_command("in.mp4", "s.jpg", 100.0, columns=10, rows=10)
    assert "tile=10x10" in arg_after(sprite, "-vf")
    assert "fps=1/1.0000" in arg_after(sprite, "-vf")


def test_progress_parser():
    p = ProgressParser(duration=10.0)
    assert p.feed("frame=10") is None
    assert p.feed("out_time_us=2500000") is None
    assert p.feed("progress=continue") == pytest.approx(25.0)
    assert p.feed("out_time_us=N/A") is None
    assert p.feed("progress=continue") == 0.0
    p.feed("out_time_us=99000000")
    assert p.feed("progress=continue") == 100.0  # clamped
    assert p.feed("progress=end") == 100.0
    assert p.feed("garbage line") is None


def test_progress_parser_zero_duration():
    p = ProgressParser(duration=0)
    p.feed("out_time_us=1000000")
    assert p.feed("progress=continue") == 0.0
