from pathlib import Path

import pytest

from app.services.ladder import select_renditions
from app.services.packaging import (
    build_master_playlist,
    describe_outputs,
    finalize_package,
    tidy_media_playlist,
)

FFMPEG_MASTER = """#EXTM3U
#EXT-X-VERSION:7
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="group_A1",NAME="audio_2",DEFAULT=YES,CHANNELS="2",URI="media_2.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="group_A1",NAME="audio_3",DEFAULT=NO,CHANNELS="2",URI="media_3.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=932168,RESOLUTION=640x360,CODECS="avc1.64001e,mp4a.40.2",AUDIO="group_A1"
media_0.m3u8

#EXT-X-STREAM-INF:BANDWIDTH=2932168,RESOLUTION=1280x720,CODECS="avc1.64001f,mp4a.40.2",AUDIO="group_A1"
media_1.m3u8
"""

MEDIA = """#EXTM3U
#EXT-X-VERSION:6
#EXT-X-TARGETDURATION:4
#EXT-X-MEDIA-SEQUENCE:1
#EXT-X-MAP:URI="init-0.m4s"
#EXTINF:4.000000,
#EXT-X-PROGRAM-DATE-TIME:2026-12-02T06:56:30.000-0600
chunk-0-00001.m4s
#EXT-X-ENDLIST
"""


def fake_output(tmp_path: Path, n_video: int, audio: bool = True) -> Path:
    (tmp_path / "manifest.mpd").write_text("<MPD/>")
    (tmp_path / "master.m3u8").write_text(FFMPEG_MASTER)
    total = n_video * (2 if audio else 1)
    for i in range(total):
        (tmp_path / f"media_{i}.m3u8").write_text(MEDIA)
        for seg in range(1, 4):
            (tmp_path / f"chunk-{i}-{seg:05d}.m4s").write_bytes(b"x")
    return tmp_path


def test_each_variant_gets_its_own_audio_group(tmp_path):
    rungs = [r for r in select_renditions(1280, 720) if r.name in ("360p", "720p")]
    outs = describe_outputs(fake_output(tmp_path, 2), rungs, 1280, 720, True)
    master = build_master_playlist(outs, FFMPEG_MASTER)

    assert 'GROUP-ID="aud-360p"' in master and 'URI="media_2.m3u8"' in master
    assert 'GROUP-ID="aud-720p"' in master and 'URI="media_3.m3u8"' in master
    lines = master.splitlines()
    i360 = lines.index("media_0.m3u8") - 1
    assert 'AUDIO="aud-360p"' in lines[i360]
    assert "BANDWIDTH=952000" in lines[i360]  # 856k peak video + 96k audio
    assert "AVERAGE-BANDWIDTH=896000" in lines[i360]
    assert 'CODECS="avc1.64001e,mp4a.40.2"' in lines[i360]
    assert "RESOLUTION=640x360" in lines[i360]
    assert "#EXT-X-INDEPENDENT-SEGMENTS" in master


def test_video_only_master_has_no_audio_groups(tmp_path):
    rungs = select_renditions(640, 360)
    outs = describe_outputs(fake_output(tmp_path, 1, audio=False), rungs, 640, 360, False)
    master = build_master_playlist(outs, FFMPEG_MASTER)
    assert "EXT-X-MEDIA" not in master
    assert "AUDIO=" not in master
    assert "BANDWIDTH=856000" in master


def test_tidy_media_playlist_is_vod():
    tidy = tidy_media_playlist(MEDIA)
    assert "PROGRAM-DATE-TIME" not in tidy
    assert "#EXT-X-PLAYLIST-TYPE:VOD" in tidy
    assert tidy.count("#EXT-X-PLAYLIST-TYPE") == 1
    assert tidy_media_playlist(tidy) == tidy  # idempotent


def test_finalize_package_rewrites_files(tmp_path):
    rungs = [r for r in select_renditions(1280, 720) if r.name in ("360p", "720p")]
    out = fake_output(tmp_path, 2)
    result = finalize_package(out, rungs, 1280, 720, True)
    assert [r.segment_count for r in result] == [3, 3]
    assert "aud-720p" in (out / "master.m3u8").read_text()
    assert "PLAYLIST-TYPE:VOD" in (out / "media_1.m3u8").read_text()


def test_finalize_package_detects_missing_outputs(tmp_path):
    with pytest.raises(FileNotFoundError):
        finalize_package(tmp_path, select_renditions(640, 360), 640, 360, True)


def test_finalize_package_detects_empty_rendition(tmp_path):
    out = fake_output(tmp_path, 1)
    for f in out.glob("chunk-0-*.m4s"):
        f.unlink()
    with pytest.raises(FileNotFoundError, match="360p"):
        finalize_package(out, select_renditions(640, 360), 640, 360, True)
