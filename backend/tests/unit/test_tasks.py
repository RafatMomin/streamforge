"""The Celery task wrapper: permanent errors are swallowed, transient ones requeue with backoff."""

import uuid

import pytest

from app.domain.states import JobStatus
from app.models import EncodingJob, Video
from app.workers import tasks
from app.workers.pipeline import PermanentJobError, TransientJobError


@pytest.fixture
def job(sync_db, monkeypatch):
    video = Video(title="t", original_filename="t.mp4", content_type="video/mp4", source_key="k")
    sync_db.add(video)
    sync_db.flush()
    job = EncodingJob(video_id=video.id, status=JobStatus.FAILED, retry_count=0)
    sync_db.add(job)
    sync_db.commit()
    monkeypatch.setattr(tasks, "get_storage", lambda: None)
    return job


def raising(exc):
    def run_job(*_a, **_k):
        raise exc

    return run_job


def test_success_returns_metrics(job, monkeypatch):
    monkeypatch.setattr(tasks, "run_job", lambda *_a, **_k: {"encode_seconds": 1.0})
    assert tasks.transcode_video.run(str(job.id)) == {"encode_seconds": 1.0}


def test_permanent_error_is_not_retried(job, monkeypatch):
    monkeypatch.setattr(tasks, "run_job", raising(PermanentJobError("bad input")))
    assert tasks.transcode_video.run(str(job.id)) == {}


def test_transient_error_requeues_with_backoff(job, monkeypatch, sync_db):
    monkeypatch.setattr(tasks, "run_job", raising(TransientJobError("s3 down")))
    retries = []

    def fake_retry(exc, countdown):
        retries.append(countdown)
        return RuntimeError("retry scheduled")

    monkeypatch.setattr(tasks.transcode_video, "retry", fake_retry)
    with pytest.raises(RuntimeError, match="retry scheduled"):
        tasks.transcode_video.run(str(job.id))
    sync_db.expire_all()
    refreshed = sync_db.get(EncodingJob, job.id)
    assert refreshed.status == JobStatus.QUEUED
    assert refreshed.retry_count == 1
    assert "retrying in 10s" in refreshed.error_message
    assert retries == [10]


def test_transient_error_gives_up_after_max_retries(job, monkeypatch, sync_db):
    job.retry_count = 3
    sync_db.commit()
    monkeypatch.setattr(tasks, "run_job", raising(TransientJobError("s3 down")))
    assert tasks.transcode_video.run(str(job.id)) == {}


def test_missing_job_with_transient_error(monkeypatch):
    monkeypatch.setattr(tasks, "get_storage", lambda: None)
    monkeypatch.setattr(tasks, "run_job", raising(TransientJobError("x")))
    assert tasks.transcode_video.run(str(uuid.uuid4())) == {}


def test_reaper_task_runs(job):
    assert tasks.reap_stale_jobs_task.run() == 0
