import pytest

from app.services.probe import ProbeError, parse_probe_output, probe

from ..conftest import requires_ffmpeg


def video_stream(**kw):
    s = {
        "codec_type": "video",
        "codec_name": "h264",
        "width": 1920,
        "height": 1080,
        "avg_frame_rate": "30000/1001",
        "r_frame_rate": "30/1",
    }
    s.update(kw)
    return s


def test_parses_typical_file():
    info = parse_probe_output(
        {
            "streams": [video_stream(), {"codec_type": "audio", "codec_name": "aac"}],
            "format": {"duration": "60.05", "format_name": "mov,mp4"},
        }
    )
    assert (info.width, info.height) == (1920, 1080)
    assert info.fps == pytest.approx(29.97, abs=0.01)
    assert info.duration == pytest.approx(60.05)
    assert info.has_audio and info.audio_codec == "aac"


def test_no_video_stream_is_rejected():
    with pytest.raises(ProbeError, match="No video stream"):
        parse_probe_output({"streams": [{"codec_type": "audio"}], "format": {"duration": "3"}})


def test_cover_art_is_not_a_video_stream():
    cover = video_stream(disposition={"attached_pic": 1})
    with pytest.raises(ProbeError):
        parse_probe_output({"streams": [cover], "format": {"duration": "3"}})


def test_rotation_swaps_dimensions():
    rotated = video_stream(side_data_list=[{"rotation": -90}])
    info = parse_probe_output({"streams": [rotated], "format": {"duration": "3"}})
    assert (info.width, info.height) == (1080, 1920)


def test_missing_duration_is_rejected():
    with pytest.raises(ProbeError, match="duration"):
        parse_probe_output({"streams": [video_stream()], "format": {}})


def test_zero_dimensions_rejected():
    with pytest.raises(ProbeError, match="dimensions"):
        parse_probe_output({"streams": [video_stream(width=0)], "format": {"duration": "3"}})


def test_fallback_frame_rate():
    s = video_stream(avg_frame_rate="0/0", r_frame_rate="25/1")
    assert parse_probe_output({"streams": [s], "format": {"duration": "1"}}).fps == 25.0


@requires_ffmpeg
def test_probe_real_file(tiny_video):
    info = probe(str(tiny_video))
    assert (info.width, info.height) == (1280, 720)
    assert info.has_audio
    assert info.duration == pytest.approx(3.0, abs=0.1)


@requires_ffmpeg
def test_probe_garbage_file(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"this is not a video" * 100)
    with pytest.raises(ProbeError, match="ffprobe could not read") as exc:
        probe(str(bad))
    assert str(tmp_path) not in str(exc.value)  # no internal paths in user-facing errors


def test_probe_missing_binary(tmp_path):
    with pytest.raises(FileNotFoundError):
        probe(str(tmp_path / "x.mp4"), ffprobe_binary="definitely-not-ffprobe")
