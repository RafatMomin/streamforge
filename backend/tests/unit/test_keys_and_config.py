import uuid

import pytest

from app.core.config import Settings
from app.services import keys

VID = uuid.UUID("12345678-1234-5678-1234-567812345678")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("My Movie (final).mp4", "My_Movie_final_.mp4"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\clip.mov", "clip.mov"),
        ("...", "upload"),
        ("", "upload"),
    ],
)
def test_sanitize_filename(raw, expected):
    assert keys.sanitize_filename(raw) == expected


def test_sanitize_truncates_but_keeps_extension():
    name = keys.sanitize_filename("a" * 300 + ".mp4")
    assert len(name) == 128 and name.endswith(".mp4")


def test_key_layout():
    assert keys.source_key(VID, "a b.mp4") == f"uploads/{VID}/a_b.mp4"
    assert not keys.source_key(VID, "x.mp4").startswith(keys.video_prefix(VID))
    assert keys.hls_master_key(VID) == f"videos/{VID}/cmaf/master.m3u8"
    assert keys.dash_manifest_key(VID) == f"videos/{VID}/cmaf/manifest.mpd"
    assert keys.image_key(VID, "poster.jpg") == f"videos/{VID}/images/poster.jpg"
    assert keys.package_prefix(VID).startswith(keys.video_prefix(VID))


def test_public_url():
    assert keys.public_url("/media/b/", "/videos/x") == "/media/b/videos/x"
    assert (
        keys.public_url("https://cdn.example.com", "videos/x") == "https://cdn.example.com/videos/x"
    )
    assert keys.public_url("/media", None) is None


@pytest.mark.parametrize(
    ("name", "ctype", "cache"),
    [
        ("master.m3u8", "application/vnd.apple.mpegurl", keys.MANIFEST_CACHE_CONTROL),
        ("manifest.mpd", "application/dash+xml", keys.MANIFEST_CACHE_CONTROL),
        ("chunk-0-00001.m4s", "video/iso.segment", keys.SEGMENT_CACHE_CONTROL),
        ("poster.JPG", "image/jpeg", keys.SEGMENT_CACHE_CONTROL),
        ("weird.bin", "application/octet-stream", keys.SEGMENT_CACHE_CONTROL),
    ],
)
def test_object_headers(name, ctype, cache):
    assert keys.object_headers(name) == (ctype, cache)


def test_manifests_short_cache_segments_long():
    assert "max-age=10" in keys.MANIFEST_CACHE_CONTROL
    assert "immutable" in keys.SEGMENT_CACHE_CONTROL


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db:5432/x")
    monkeypatch.setenv("S3_ENDPOINT_URL", "")
    monkeypatch.setenv("CORS_ORIGINS", '["https://a.example","https://b.example"]')
    monkeypatch.setenv("SEGMENT_DURATION_SECONDS", "6")
    monkeypatch.setenv("TOXIPROXY_ENABLED", "true")
    s = Settings(_env_file=None)
    assert s.sync_database_url == "postgresql+psycopg://u:p@db:5432/x"
    assert s.s3_endpoint_url is None  # empty string means "real AWS"
    assert s.cors_origins == ["https://a.example", "https://b.example"]
    assert s.segment_duration_seconds == 6
    assert s.toxiproxy_enabled is True


def test_settings_reject_bad_segment_duration(monkeypatch):
    monkeypatch.setenv("SEGMENT_DURATION_SECONDS", "0")
    with pytest.raises(ValueError):
        Settings(_env_file=None)


def test_sqlite_sync_url():
    s = Settings(_env_file=None, database_url="sqlite+aiosqlite:///x.db")
    assert s.sync_database_url == "sqlite:///x.db"
