"""Thin seam between the API and Celery so the API never imports worker internals directly."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def enqueue_job(job_id: str) -> str:
    from app.workers.tasks import transcode_video

    result = transcode_video.apply_async(args=(job_id,), task_id=job_id + ":" + _suffix())
    return str(result.id)


def revoke_task(task_id: str | None) -> None:
    if not task_id:
        return
    from app.workers.celery_app import celery_app

    try:
        celery_app.control.revoke(task_id)
    except Exception as exc:  # broker hiccups must not break cancel/delete
        logger.warning("could not revoke task %s: %s", task_id, exc)


def _suffix() -> str:
    import secrets

    return secrets.token_hex(4)
