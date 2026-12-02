from __future__ import annotations

import uuid
from typing import Annotated, Any

from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from starlette.concurrency import run_in_threadpool

from app.api.deps import SessionDep, SettingsDep, StorageDep
from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    ValidationFailedError,
)
from app.core.ratelimit import rate_limit
from app.domain.states import VideoStatus
from app.models import Video
from app.schemas import (
    CompleteRequest,
    Page,
    PresignedPartOut,
    PresignRequest,
    PresignResponse,
    VideoOut,
)
from app.services import catalog, keys

router = APIRouter(prefix="/videos", tags=["videos"])

ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"description": "Not found"},
    409: {"description": "Conflict"},
    413: {"description": "File too large"},
    415: {"description": "Unsupported media type"},
    422: {"description": "Validation error"},
    429: {"description": "Rate limited"},
}


# Explicit table: Python's mimetypes depends on the host OS registry, and Linux images don't know
# .mkv, so an upload that worked on Windows would be rejected in the Docker container.
VIDEO_EXTENSIONS = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".avi": "video/x-msvideo",
    ".mpeg": "video/mpeg",
    ".mpg": "video/mpeg",
}


def _resolve_content_type(filename: str, declared: str | None, settings: Settings) -> str:
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    candidates = [declared or "", VIDEO_EXTENSIONS.get(ext, "")]
    for ct in candidates:
        if ct in settings.allowed_content_types:
            return ct
    raise UnsupportedMediaTypeError(
        f"Unsupported file type '{declared or 'unknown'}'",
        details={"allowed": settings.allowed_content_types},
    )


@router.post(
    "/upload",
    response_model=VideoOut,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a video (multipart, streamed to storage)",
    responses=ERRORS,
    dependencies=[Depends(rate_limit("upload"))],
)
async def upload_video(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    storage: StorageDep,
    file: Annotated[UploadFile, File(description="Video file")],
    title: Annotated[str | None, Form(max_length=255)] = None,
) -> VideoOut:
    """Streams the multipart body to object storage in chunks (the file is spooled by the
    multipart parser, never held fully in memory). Returns the new video; submit a job with
    `POST /api/v1/jobs` to transcode it."""
    declared_len = int(request.headers.get("content-length") or 0)
    if declared_len > settings.max_upload_bytes + 1024 * 1024:
        raise PayloadTooLargeError(
            "File exceeds the maximum upload size",
            details={"max_bytes": settings.max_upload_bytes},
        )
    filename = file.filename or "upload.mp4"
    content_type = _resolve_content_type(filename, file.content_type, settings)
    size = file.size
    if size is not None and size > settings.max_upload_bytes:
        raise PayloadTooLargeError(
            "File exceeds the maximum upload size",
            details={"max_bytes": settings.max_upload_bytes},
        )
    if size == 0:
        raise ValidationFailedError("Uploaded file is empty")

    video_id = uuid.uuid4()
    key = keys.source_key(video_id, filename)
    await run_in_threadpool(storage.upload_fileobj, file.file, key, content_type)

    video = Video(
        id=video_id,
        title=(title or filename.rsplit(".", 1)[0])[:255],
        original_filename=filename[:512],
        content_type=content_type,
        size_bytes=size,
        source_key=key,
        status=VideoStatus.UPLOADED,
    )
    session.add(video)
    await session.commit()
    return catalog.video_to_out(await catalog.get_video(session, video_id), settings)


@router.post(
    "/upload/presign",
    response_model=PresignResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start a presigned S3 multipart upload (browser uploads directly to storage)",
    responses=ERRORS,
    dependencies=[Depends(rate_limit("upload"))],
)
async def presign_upload(
    body: PresignRequest, session: SessionDep, settings: SettingsDep, storage: StorageDep
) -> PresignResponse:
    if body.size_bytes > settings.max_upload_bytes:
        raise PayloadTooLargeError(
            "File exceeds the maximum upload size",
            details={"max_bytes": settings.max_upload_bytes},
        )
    content_type = _resolve_content_type(body.filename, body.content_type, settings)
    video_id = uuid.uuid4()
    key = keys.source_key(video_id, body.filename)
    part_count, part_size = catalog.part_count_for(
        body.size_bytes, settings.multipart_part_size_bytes
    )
    upload_id = await run_in_threadpool(storage.create_multipart_upload, key, content_type)
    parts = await run_in_threadpool(storage.presign_parts, key, upload_id, part_count)

    session.add(
        Video(
            id=video_id,
            title=(body.title or body.filename.rsplit(".", 1)[0])[:255],
            original_filename=body.filename,
            content_type=content_type,
            size_bytes=body.size_bytes,
            source_key=key,
            status=VideoStatus.UPLOADING,
            multipart_upload_id=upload_id,
        )
    )
    await session.commit()
    return PresignResponse(
        video_id=video_id,
        key=key,
        upload_id=upload_id,
        part_size=part_size,
        parts=[PresignedPartOut(part_number=p.part_number, url=p.url) for p in parts],
    )


@router.post(
    "/upload/complete",
    response_model=VideoOut,
    summary="Complete a presigned multipart upload",
    responses=ERRORS,
)
async def complete_upload(
    body: CompleteRequest, session: SessionDep, settings: SettingsDep, storage: StorageDep
) -> VideoOut:
    video = await catalog.get_video(session, body.video_id)
    if video.status != VideoStatus.UPLOADING or not video.multipart_upload_id:
        raise ConflictError("Video has no multipart upload in progress")
    try:
        await run_in_threadpool(
            storage.complete_multipart_upload,
            video.source_key,
            video.multipart_upload_id,
            [(p.part_number, p.etag) for p in body.parts],
        )
        head = await run_in_threadpool(storage.head, video.source_key)
    except ClientError as exc:
        raise ValidationFailedError(
            "Could not complete multipart upload", details={"reason": str(exc)}
        ) from exc
    video.size_bytes = int(head.get("ContentLength", video.size_bytes or 0))
    video.status = VideoStatus.UPLOADED
    video.multipart_upload_id = None
    await session.commit()
    return catalog.video_to_out(await catalog.get_video(session, video.id), settings)


@router.get("", response_model=Page[VideoOut], summary="List videos")
async def list_videos(
    session: SessionDep,
    settings: SettingsDep,
    status_: Annotated[VideoStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 24,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[VideoOut]:
    rows, total = await catalog.list_videos(session, limit=limit, offset=offset, status=status_)
    return Page(
        items=[catalog.video_to_out(v, settings) for v in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{video_id}",
    response_model=VideoOut,
    summary="Get a video, its manifest URLs and renditions",
    responses={404: ERRORS[404]},
)
async def get_video(video_id: uuid.UUID, session: SessionDep, settings: SettingsDep) -> VideoOut:
    return catalog.video_to_out(await catalog.get_video(session, video_id), settings)


@router.delete(
    "/{video_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a video and all of its storage objects",
    responses={404: ERRORS[404]},
)
async def delete_video(video_id: uuid.UUID, session: SessionDep, storage: StorageDep) -> Response:
    await catalog.delete_video(session, storage, video_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
