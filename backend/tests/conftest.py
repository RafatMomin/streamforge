from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

# ---- environment must be set before any app module reads settings -----------------------
_TMP = Path(os.environ.get("SF_TEST_TMP", Path(__file__).parent / ".tmp"))
_TMP.mkdir(exist_ok=True)
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("LOG_JSON", "false")
os.environ.setdefault("LOG_LEVEL", "WARNING")
os.environ.setdefault("DATABASE_URL", f"sqlite+aiosqlite:///{(_TMP / 'test.db').as_posix()}")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1/0")  # nothing listens here
os.environ["S3_ENDPOINT_URL"] = ""  # moto intercepts real AWS endpoints
os.environ["S3_PUBLIC_ENDPOINT_URL"] = ""
os.environ["S3_BUCKET"] = "sf-test"
os.environ["AWS_ACCESS_KEY_ID"] = "testing"
os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"
os.environ["TOXIPROXY_ENABLED"] = "false"
os.environ["MEDIA_PUBLIC_BASE_URL"] = "/media/sf-test"
os.environ["FFMPEG_PRESET"] = "ultrafast"

import httpx  # noqa: E402
from moto import mock_aws  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.ratelimit import reset_limiter  # noqa: E402
from app.db import (  # noqa: E402
    get_async_engine,
    get_async_sessionmaker,
    get_sync_engine,
    get_sync_sessionmaker,
)
from app.models import Base  # noqa: E402
from app.storage import ObjectStorage, get_storage  # noqa: E402

FFMPEG = shutil.which("ffmpeg")
requires_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not on PATH")


@pytest.fixture(autouse=True)
def _fresh_state() -> Iterator[None]:
    get_settings.cache_clear()
    get_storage.cache_clear()
    reset_limiter()
    engine = get_sync_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    get_sync_engine().dispose()


@pytest.fixture
def aws() -> Iterator[ObjectStorage]:
    with mock_aws():
        get_storage.cache_clear()
        storage = get_storage()
        storage.ensure_bucket()
        yield storage
    get_storage.cache_clear()


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def fake_enqueue(job_id: str) -> str:
        calls.append(job_id)
        return f"task-{job_id}-{len(calls)}"

    from app.workers import dispatch

    monkeypatch.setattr(dispatch, "enqueue_job", fake_enqueue)
    monkeypatch.setattr(dispatch, "revoke_task", lambda _tid: None)
    return calls


@pytest.fixture
async def client(aws: ObjectStorage, enqueued: list[str]) -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await get_async_engine().dispose()
    get_async_engine.cache_clear()
    get_async_sessionmaker.cache_clear()


@pytest.fixture
def sync_db() -> Iterator[object]:
    session = get_sync_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


def make_video(
    path: Path, *, seconds: float = 3, size: str = "1280x720", audio: bool = True
) -> Path:
    assert FFMPEG is not None
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
    cmd += ["-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30"]
    if audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"]
    cmd += ["-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio:
        cmd += ["-c:a", "aac", "-shortest"]
    cmd.append(str(path))
    subprocess.run(cmd, check=True)
    return path


@pytest.fixture(scope="session")
def tiny_video() -> Path:
    if FFMPEG is None:
        pytest.skip("ffmpeg not on PATH")
    path = _TMP / "tiny_720p.mp4"
    if not path.exists():
        make_video(path)
    return path
