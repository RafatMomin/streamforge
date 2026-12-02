from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import StreamingResponse

from app.api.deps import SessionDep, SettingsDep
from app.db import get_async_sessionmaker
from app.domain.states import TERMINAL_STATES, JobStatus
from app.models import EncodingJob
from app.schemas import JobCreate, JobOut, Page
from app.services import catalog

router = APIRouter(prefix="/jobs", tags=["jobs"])

ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"description": "Not found"},
    409: {"description": "Invalid state transition / conflict"},
    422: {"description": "Validation error"},
}


@router.post(
    "",
    response_model=JobOut,
    status_code=status.HTTP_201_CREATED,
    summary="Submit an encoding job (idempotent while a job is active)",
    responses={200: {"description": "An active job already existed and is returned"}, **ERRORS},
)
async def create_job(
    body: JobCreate, response: Response, session: SessionDep, settings: SettingsDep
) -> JobOut:
    job, created = await catalog.submit_job(
        session, settings, body.video_id, body.renditions, body.segment_duration
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return JobOut.model_validate(job)


@router.get("", response_model=Page[JobOut], summary="List jobs")
async def list_jobs(
    session: SessionDep,
    status_: Annotated[JobStatus | None, Query(alias="status")] = None,
    video_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[JobOut]:
    rows, total = await catalog.list_jobs(
        session, limit=limit, offset=offset, status=status_, video_id=video_id
    )
    return Page(
        items=[JobOut.model_validate(j) for j in rows], total=total, limit=limit, offset=offset
    )


@router.get(
    "/{job_id}",
    response_model=JobOut,
    summary="Job status, stage, progress and error",
    responses={404: ERRORS[404]},
)
async def get_job(job_id: uuid.UUID, session: SessionDep) -> JobOut:
    return JobOut.model_validate(await catalog.get_job(session, job_id))


@router.post(
    "/{job_id}/retry",
    response_model=JobOut,
    summary="Retry a failed or cancelled job",
    responses=ERRORS,
)
async def retry_job(job_id: uuid.UUID, session: SessionDep) -> JobOut:
    return JobOut.model_validate(await catalog.retry_job(session, job_id))


@router.post(
    "/{job_id}/cancel", response_model=JobOut, summary="Cancel an active job", responses=ERRORS
)
async def cancel_job(job_id: uuid.UUID, session: SessionDep) -> JobOut:
    return JobOut.model_validate(await catalog.cancel_job(session, job_id))


@router.get(
    "/{job_id}/events",
    summary="Server-Sent Events stream of job progress",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}, 404: ERRORS[404]},
)
async def job_events(job_id: uuid.UUID, session: SessionDep) -> StreamingResponse:
    await catalog.get_job(session, job_id)  # 404 early
    return StreamingResponse(
        _event_stream(job_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _event_stream(
    job_id: uuid.UUID, interval: float = 1.0, max_seconds: float = 3600
) -> AsyncIterator[str]:
    last: str | None = None
    elapsed = 0.0
    idle = 0.0
    maker = get_async_sessionmaker()
    while elapsed < max_seconds:
        async with maker() as s:
            job = await s.get(EncodingJob, job_id)
            if job is None:
                yield f"event: deleted\ndata: {json.dumps({'id': str(job_id)})}\n\n"
                return
            payload = JobOut.model_validate(job).model_dump_json()
            terminal = job.status in TERMINAL_STATES
        if payload != last:
            last = payload
            idle = 0.0
            yield f"event: progress\ndata: {payload}\n\n"
        elif idle >= 15:
            idle = 0.0
            yield ": keep-alive\n\n"
        if terminal:
            yield f"event: done\ndata: {json.dumps({'id': str(job_id)})}\n\n"
            return
        await asyncio.sleep(interval)
        elapsed += interval
        idle += interval
