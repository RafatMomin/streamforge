"""Storage key layout.

uploads/{id}/{filename}             raw upload            (private)
videos/{id}/cmaf/manifest.mpd       DASH manifest   } same fMP4/CMAF segments   (public read)
videos/{id}/cmaf/master.m3u8        HLS master      } referenced by both
videos/{id}/cmaf/*.m4s              init + media segments
videos/{id}/images/{thumb,poster,sprite}.jpg

Keeping raw uploads under a separate top-level prefix means one simple rule ("anonymous read on
``videos/*``") publishes playback assets without ever exposing the original files.
"""

from __future__ import annotations

import re
import uuid
from pathlib import PurePosixPath

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(name: str, max_len: int = 128) -> str:
    base = PurePosixPath(name.replace("\\", "/")).name or "upload"
    cleaned = _SAFE.sub("_", base).strip("._") or "upload"
    if len(cleaned) > max_len:
        stem, dot, ext = cleaned.rpartition(".")
        cleaned = (stem[: max_len - len(ext) - 1] + "." + ext) if dot else cleaned[:max_len]
    return cleaned


def video_prefix(video_id: uuid.UUID | str) -> str:
    return f"videos/{video_id}/"


def upload_prefix(video_id: uuid.UUID | str) -> str:
    return f"uploads/{video_id}/"


def source_key(video_id: uuid.UUID | str, filename: str) -> str:
    return f"{upload_prefix(video_id)}{sanitize_filename(filename)}"


def package_prefix(video_id: uuid.UUID | str) -> str:
    return f"{video_prefix(video_id)}cmaf/"


def hls_master_key(video_id: uuid.UUID | str) -> str:
    return f"{package_prefix(video_id)}master.m3u8"


def dash_manifest_key(video_id: uuid.UUID | str) -> str:
    return f"{package_prefix(video_id)}manifest.mpd"


def image_key(video_id: uuid.UUID | str, name: str) -> str:
    return f"{video_prefix(video_id)}images/{name}"


def public_url(base_url: str, key: str | None) -> str | None:
    if not key:
        return None
    return f"{base_url.rstrip('/')}/{key.lstrip('/')}"


_MANIFEST_EXT = {".m3u8", ".mpd"}
CONTENT_TYPES = {
    ".m3u8": "application/vnd.apple.mpegurl",
    ".mpd": "application/dash+xml",
    ".m4s": "video/iso.segment",
    ".mp4": "video/mp4",
    ".m4a": "audio/mp4",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".json": "application/json",
}
MANIFEST_CACHE_CONTROL = "public, max-age=10"
SEGMENT_CACHE_CONTROL = "public, max-age=31536000, immutable"


def object_headers(filename: str) -> tuple[str, str]:
    """(Content-Type, Cache-Control) for a packaged output file."""
    suffix = PurePosixPath(filename).suffix.lower()
    content_type = CONTENT_TYPES.get(suffix, "application/octet-stream")
    cache = MANIFEST_CACHE_CONTROL if suffix in _MANIFEST_EXT else SEGMENT_CACHE_CONTROL
    return content_type, cache
