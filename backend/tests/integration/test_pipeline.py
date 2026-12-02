"""End-to-end pipeline with real FFmpeg: upload -> job -> READY, plus failure paths."""

import uuid
import xml.etree.ElementTree as ET

import pytest

from app.core.config import get_settings
from app.domain.states import JobStatus, VideoStatus
from app.models import EncodingJob, Video
from app.storage import StorageError
from app.workers.pipeline import PermanentJobError, TransientJobError, run_job

from ..conftest import make_video, requires_ffmpeg

pytestmark = [pytest.mark.slow, requires_ffmpeg]


async def upload_file(client, path, name="clip.mp4"):
    data = path.read_bytes()  # tiny test file; blocking read is fine here
    r = await client.post("/api/v1/videos/upload", files={"file": (name, data, "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def submit(client, vid, **body):
    r = await client.post("/api/v1/jobs", json={"video_id": vid, **body})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_upload_to_ready_with_real_ffmpeg(client, aws, sync_db, tiny_video, tmp_path):
    vid = await upload_file(client, tiny_video)
    job_id = await submit(client, vid, segment_duration=1)

    metrics = run_job(sync_db, uuid.UUID(job_id), get_settings(), aws, work_root=str(tmp_path))

    job = (await client.get(f"/api/v1/jobs/{job_id}")).json()
    assert job["status"] == "READY", job["error_message"]
    assert job["progress"] == 100
    assert job["started_at"] and job["finished_at"]
    assert job["metrics"]["renditions"] == ["360p", "480p", "720p"]  # no 1080p upscale
    assert metrics["encode_seconds"] > 0
    assert metrics["segments"] >= 9  # 3 renditions x ~3 one-second segments
    assert list(tmp_path.iterdir()) == []  # temp dir cleaned up

    video = (await client.get(f"/api/v1/videos/{vid}")).json()
    assert video["status"] == "READY"
    assert (video["source_width"], video["source_height"]) == (1280, 720)
    assert video["duration_seconds"] == pytest.approx(3.0, abs=0.1)
    assert video["hls_url"].endswith(f"videos/{vid}/cmaf/master.m3u8")
    assert video["dash_url"].endswith(f"videos/{vid}/cmaf/manifest.mpd")
    assert [r["name"] for r in video["renditions"]] == ["360p", "480p", "720p"]
    assert all(r["segment_count"] >= 3 for r in video["renditions"])
    assert all(r["codec"].startswith("avc1.") for r in video["renditions"])

    prefix = f"videos/{vid}/cmaf/"
    master = aws.client.get_object(Bucket=aws.bucket, Key=prefix + "master.m3u8")
    assert master["ContentType"] == "application/vnd.apple.mpegurl"
    assert master["CacheControl"] == "public, max-age=10"
    text = master["Body"].read().decode()
    assert text.count("#EXT-X-STREAM-INF") == 3
    assert 'AUDIO="aud-720p"' in text and "RESOLUTION=1280x720" in text

    seg = aws.head(prefix + "chunk-0-00001.m4s")
    assert seg["ContentType"] == "video/iso.segment"
    assert "immutable" in seg["CacheControl"]

    mpd_body = aws.client.get_object(Bucket=aws.bucket, Key=prefix + "manifest.mpd")["Body"].read()
    mpd = ET.fromstring(mpd_body)
    ns = {"d": "urn:mpeg:dash:schema:mpd:2011"}
    assert mpd.get("type") == "static"
    heights = sorted(int(r.get("height")) for r in mpd.iterfind(".//d:Representation[@height]", ns))
    assert heights == [360, 480, 720]

    for name in ("thumbnail.jpg", "poster.jpg", "sprite.jpg"):
        assert aws.exists(f"videos/{vid}/images/{name}")


async def test_keyframes_are_aligned_across_renditions(client, aws, sync_db, tiny_video, tmp_path):
    """Every rendition's segment N must have identical duration (same IDR boundaries)."""
    vid = await upload_file(client, tiny_video)
    job_id = await submit(client, vid, segment_duration=1)
    run_job(sync_db, uuid.UUID(job_id), get_settings(), aws)
    prefix = f"videos/{vid}/cmaf/"
    durations = []
    for i in range(3):
        body = aws.client.get_object(Bucket=aws.bucket, Key=f"{prefix}media_{i}.m3u8")["Body"]
        durations.append(
            [ln for ln in body.read().decode().splitlines() if ln.startswith("#EXTINF")]
        )
    assert durations[0] == durations[1] == durations[2]


async def test_video_without_audio(client, aws, sync_db, tmp_path):
    src = make_video(tmp_path / "silent.mp4", seconds=2, size="640x360", audio=False)
    vid = await upload_file(client, src, "silent.mp4")
    job_id = await submit(client, vid)
    run_job(sync_db, uuid.UUID(job_id), get_settings(), aws)
    video = (await client.get(f"/api/v1/videos/{vid}")).json()
    assert video["status"] == "READY"
    assert video["renditions"][0]["audio_bitrate"] == 0


async def test_corrupt_file_fails_without_retry(client, aws, sync_db, tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"garbage" * 1000)
    vid = await upload_file(client, bad)
    job_id = await submit(client, vid)

    with pytest.raises(PermanentJobError):
        run_job(sync_db, uuid.UUID(job_id), get_settings(), aws)

    job = (await client.get(f"/api/v1/jobs/{job_id}")).json()
    assert job["status"] == "FAILED"
    assert "ffprobe could not read the file" in job["error_message"]
    assert (await client.get(f"/api/v1/videos/{vid}")).json()["status"] == "FAILED"

    # The failed job can be retried through the API.
    r = await client.post(f"/api/v1/jobs/{job_id}/retry")
    assert r.status_code == 200 and r.json()["status"] == "QUEUED"


async def test_ffmpeg_failure_records_stderr_tail(client, aws, sync_db, tiny_video, monkeypatch):
    vid = await upload_file(client, tiny_video)
    job_id = await submit(client, vid)
    monkeypatch.setattr(get_settings(), "ffmpeg_preset", "not-a-real-preset")
    with pytest.raises(PermanentJobError):
        run_job(sync_db, uuid.UUID(job_id), get_settings(), aws)
    job = sync_db.get(EncodingJob, uuid.UUID(job_id))
    assert job.status == JobStatus.FAILED
    assert "FFmpeg exited with code" in job.error_message
    assert "ffmpeg stderr (tail)" in job.error_message


async def test_storage_outage_is_transient(client, aws, sync_db, tiny_video, monkeypatch):
    vid = await upload_file(client, tiny_video)
    job_id = await submit(client, vid)

    def broken_upload(*_a, **_k):
        raise StorageError("connection reset")

    monkeypatch.setattr(aws, "upload_file", broken_upload)
    with pytest.raises(TransientJobError):
        run_job(sync_db, uuid.UUID(job_id), get_settings(), aws)
    job = sync_db.get(EncodingJob, uuid.UUID(job_id))
    assert job.status == JobStatus.FAILED and "Storage error" in job.error_message


async def test_cancelled_job_is_skipped(client, aws, sync_db, tiny_video):
    vid = await upload_file(client, tiny_video)
    job_id = await submit(client, vid)
    await client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert run_job(sync_db, uuid.UUID(job_id), get_settings(), aws) == {}
    assert sync_db.get(Video, uuid.UUID(vid)).status == VideoStatus.UPLOADED


async def test_cancel_during_transcode_stops_ffmpeg(client, aws, sync_db, tiny_video, monkeypatch):
    vid = await upload_file(client, tiny_video)
    job_id = await submit(client, vid)

    from app.workers import pipeline

    real_is_cancelled = pipeline.JobContext.is_cancelled

    def cancel_now(self):
        job = self.session.get(EncodingJob, self.job_id)
        if job.status == JobStatus.TRANSCODING:
            job.status = JobStatus.CANCELLED
            self.session.commit()
        return real_is_cancelled(self)

    monkeypatch.setattr(pipeline.JobContext, "is_cancelled", cancel_now)
    import app.services.ffmpeg as ff

    monkeypatch.setattr(ff, "CANCEL_CHECK_INTERVAL", 0.0)
    assert run_job(sync_db, uuid.UUID(job_id), get_settings(), aws) == {}
    sync_db.expire_all()
    assert sync_db.get(EncodingJob, uuid.UUID(job_id)).status == JobStatus.CANCELLED
    assert not aws.exists(f"videos/{vid}/cmaf/master.m3u8")
