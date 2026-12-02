from __future__ import annotations

import logging
import uuid
from typing import Any

from celery import Task

from app.core.config import get_settings
from app.db import sync_session
from app.domain.states import JobStatus
from app.models import EncodingJob
from app.storage import get_storage
from app.workers.celery_app import celery_app
from app.workers.pipeline import PermanentJobError, TransientJobError, reap_stale_jobs, run_job

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, name="streamforge.transcode_video", max_retries=None)
def transcode_video(self: Task[Any, Any], job_id: str) -> dict[str, Any]:
    settings = get_settings()
    with sync_session() as session:
        try:
            return run_job(session, uuid.UUID(job_id), settings, get_storage())
        except PermanentJobError:
            return {}  # already recorded on the job; bad input is never retried
        except TransientJobError as exc:
            job = session.get(EncodingJob, uuid.UUID(job_id))
            if job is None or job.retry_count >= settings.job_max_retries:
                logger.error("transient error, retries exhausted: %s", exc)
                return {}
            countdown = 10 * 2**job.retry_count  # 10s, 20s, 40s ...
            job.status = JobStatus.QUEUED
            job.current_stage = "retry scheduled"
            job.error_message = f"Transient error, retrying in {countdown}s: {exc}"
            job.retry_count += 1
            session.commit()
            raise self.retry(exc=exc, countdown=countdown) from exc


@celery_app.task(name="streamforge.reap_stale_jobs")
def reap_stale_jobs_task() -> int:
    settings = get_settings()
    with sync_session() as session:
        count = reap_stale_jobs(session, settings.stale_job_timeout_seconds)
    if count:
        logger.warning("reaped %d stale jobs", count)
    return count
