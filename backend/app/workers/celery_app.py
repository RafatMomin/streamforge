from __future__ import annotations

from celery import Celery
from celery.signals import setup_logging, task_prerun

from app.core.config import get_settings
from app.core.logging import configure_logging, job_id_var

settings = get_settings()

celery_app = Celery("streamforge", broker=settings.redis_url, include=["app.workers.tasks"])
celery_app.conf.update(
    task_ignore_result=True,
    task_serializer="json",
    accept_content=["json"],
    # Crash safety: a task is acked only after it finishes, and re-delivered if the worker dies.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_transport_options={"visibility_timeout": 4 * 3600},
    broker_connection_retry_on_startup=True,
    worker_hijack_root_logger=False,
    timezone="UTC",
    beat_schedule={
        "reap-stale-jobs": {"task": "streamforge.reap_stale_jobs", "schedule": 60.0},
    },
)


@setup_logging.connect
def _setup_logging(**_: object) -> None:
    configure_logging(settings.log_level, settings.log_json)


@task_prerun.connect
def _bind_job_id(args: tuple[object, ...] | None = None, **_: object) -> None:
    if args:
        job_id_var.set(str(args[0]))
