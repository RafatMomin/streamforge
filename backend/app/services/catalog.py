"""Async application services used by the API: videos and jobs."""

from __future__ import annotations

import contextlib
import math
import uuid

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.domain.states import ACTIVE_STATES, JobStatus, VideoStatus, assert_transition
from app.models import EncodingJob, Video, utcnow
from app.schemas import JobOut, RenditionOut, VideoOut
from app.services import keys
from app.services.ladder import LADDER_BY_NAME
from app.storage import ObjectStorage
from app.workers import dispatch

# --------------------------------------------------------------------------- serialization


def video_to_out(video: Video, settings: Settings) -> VideoOut:
    base = settings.media_public_base_url
    latest = video.jobs[-1] if video.jobs else None
    return VideoOut(
        id=video.id,
        title=video.title,
        original_filename=video.original_filename,
        content_type=video.content_type,
        size_bytes=video.size_bytes,
        status=video.status,
        duration_seconds=video.duration_seconds,
        source_width=video.source_width,
        source_height=video.source_height,
        source_fps=video.source_fps,
        source_codec=video.source_codec,
        thumbnail_url=keys.public_url(base, video.thumbnail_key),
        poster_url=keys.public_url(base, video.poster_key),
        sprite_url=keys.public_url(base, video.sprite_key),
        hls_url=keys.public_url(base, video.hls_master_key),
        dash_url=keys.public_url(base, video.dash_manifest_key),
        renditions=[RenditionOut.model_validate(r) for r in video.renditions],
        latest_job=JobOut.model_validate(latest) if latest else None,
        created_at=video.created_at,
        updated_at=video.updated_at,
    )


def _video_query() -> Select[tuple[Video]]:
    return select(Video).options(selectinload(Video.jobs), selectinload(Video.renditions))


# --------------------------------------------------------------------------- videos


async def get_video(session: AsyncSession, video_id: uuid.UUID) -> Video:
    video = (await session.execute(_video_query().where(Video.id == video_id))).scalar_one_or_none()
    if video is None:
        raise NotFoundError(f"Video {video_id} not found")
    return video


async def list_videos(
    session: AsyncSession, *, limit: int, offset: int, status: VideoStatus | None = None
) -> tuple[list[Video], int]:
    query = _video_query().order_by(Video.created_at.desc())
    count_q = select(func.count()).select_from(Video)
    if status is not None:
        query = query.where(Video.status == status)
        count_q = count_q.where(Video.status == status)
    total = (await session.execute(count_q)).scalar_one()
    rows = (await session.execute(query.limit(limit).offset(offset))).scalars().all()
    return list(rows), int(total)


async def delete_video(session: AsyncSession, storage: ObjectStorage, video_id: uuid.UUID) -> None:
    video = await get_video(session, video_id)
    for job in video.jobs:
        if job.status in ACTIVE_STATES:
            job.status = JobStatus.CANCELLED
            job.finished_at = utcnow()
            dispatch.revoke_task(job.celery_task_id)
    if video.multipart_upload_id:
        with contextlib.suppress(Exception):  # upload may already be completed or expired
            await run_in_threadpool(
                storage.abort_multipart_upload, video.source_key, video.multipart_upload_id
            )
    for prefix in (keys.upload_prefix(video.id), keys.video_prefix(video.id)):
        await run_in_threadpool(storage.delete_prefix, prefix)
    await session.delete(video)
    await session.commit()


def part_count_for(size_bytes: int, part_size: int) -> tuple[int, int]:
    """S3 allows at most 10,000 parts; grow the part size for very large files."""
    part_size = max(part_size, 5 * 1024 * 1024, math.ceil(size_bytes / 10_000))
    return math.ceil(size_bytes / part_size), part_size


# --------------------------------------------------------------------------- jobs


async def get_job(session: AsyncSession, job_id: uuid.UUID) -> EncodingJob:
    job = await session.get(EncodingJob, job_id)
    if job is None:
        raise NotFoundError(f"Job {job_id} not found")
    return job


async def list_jobs(
    session: AsyncSession,
    *,
    limit: int,
    offset: int,
    status: JobStatus | None = None,
    video_id: uuid.UUID | None = None,
) -> tuple[list[EncodingJob], int]:
    query = select(EncodingJob).order_by(EncodingJob.created_at.desc())
    count_q = select(func.count()).select_from(EncodingJob)
    if status is not None:
        query = query.where(EncodingJob.status == status)
        count_q = count_q.where(EncodingJob.status == status)
    if video_id is not None:
        query = query.where(EncodingJob.video_id == video_id)
        count_q = count_q.where(EncodingJob.video_id == video_id)
    total = (await session.execute(count_q)).scalar_one()
    rows = (await session.execute(query.limit(limit).offset(offset))).scalars().all()
    return list(rows), int(total)


async def submit_job(
    session: AsyncSession,
    settings: Settings,
    video_id: uuid.UUID,
    renditions: list[str] | None,
    segment_duration: int | None,
) -> tuple[EncodingJob, bool]:
    """Create and enqueue a job. Returns (job, created). Idempotent while a job is active."""
    video = await get_video(session, video_id)
    if video.status == VideoStatus.UPLOADING:
        raise ConflictError("Video upload has not been completed yet")
    if renditions:
        unknown = sorted(set(renditions) - LADDER_BY_NAME.keys())
        if unknown:
            raise ValidationFailedError(
                "Unknown renditions requested",
                details={"unknown": unknown, "allowed": list(LADDER_BY_NAME)},
            )

    active = next((j for j in reversed(video.jobs) if j.status in ACTIVE_STATES), None)
    if active is not None:
        return active, False

    job = EncodingJob(
        video_id=video.id,
        status=JobStatus.QUEUED,
        progress=0.0,
        current_stage="queued",
        requested_renditions=(
            sorted(set(renditions), key=list(LADDER_BY_NAME).index) if renditions else None
        ),
        segment_duration=segment_duration or settings.segment_duration_seconds,
    )
    session.add(job)
    video.status = VideoStatus.PROCESSING
    await session.commit()
    await _enqueue(session, job)
    return job, True


async def retry_job(session: AsyncSession, job_id: uuid.UUID) -> EncodingJob:
    job = await get_job(session, job_id)
    assert_transition(job.status, JobStatus.QUEUED)
    video = await get_video(session, job.video_id)
    if any(j.status in ACTIVE_STATES and j.id != job.id for j in video.jobs):
        raise ConflictError("Another job for this video is already running")
    job.status = JobStatus.QUEUED
    job.progress = 0.0
    job.current_stage = "queued"
    job.error_message = None
    job.retry_count += 1
    job.started_at = None
    job.finished_at = None
    video.status = VideoStatus.PROCESSING
    await session.commit()
    await _enqueue(session, job)
    return job


async def cancel_job(session: AsyncSession, job_id: uuid.UUID) -> EncodingJob:
    job = await get_job(session, job_id)
    assert_transition(job.status, JobStatus.CANCELLED)
    job.status = JobStatus.CANCELLED
    job.current_stage = "cancelled"
    job.finished_at = utcnow()
    video = await session.get(Video, job.video_id)
    if video is not None:
        video.status = VideoStatus.READY if video.hls_master_key else VideoStatus.UPLOADED
    await session.commit()
    dispatch.revoke_task(job.celery_task_id)
    return job


async def _enqueue(session: AsyncSession, job: EncodingJob) -> None:
    task_id = await run_in_threadpool(dispatch.enqueue_job, str(job.id))
    job.celery_task_id = task_id
    await session.commit()
    await session.refresh(job)
