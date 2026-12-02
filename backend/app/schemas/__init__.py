"""Pydantic v2 request/response models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.domain.states import JobStatus, VideoStatus

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class RenditionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str = Field(examples=["720p"])
    width: int = Field(examples=[1280])
    height: int = Field(examples=[720])
    video_bitrate: int = Field(examples=[2_800_000])
    audio_bitrate: int = Field(examples=[128_000])
    codec: str = Field(examples=["avc1.64001f"])
    segment_count: int = Field(examples=[15])


class JobOut(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "1f0c8f5e-7d5f-4a8a-9c51-3c6d1f7e2b10",
                "video_id": "6d1f5a2e-2b9c-4d2e-8f5a-0b1c2d3e4f50",
                "status": "TRANSCODING",
                "progress": 42.5,
                "current_stage": "transcoding",
                "error_message": None,
                "retry_count": 0,
                "requested_renditions": None,
                "segment_duration": 4,
            }
        },
    )

    id: uuid.UUID
    video_id: uuid.UUID
    status: JobStatus
    progress: float
    current_stage: str | None
    error_message: str | None
    retry_count: int
    requested_renditions: list[str] | None
    segment_duration: int
    metrics: dict[str, Any] | None = None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class VideoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    original_filename: str
    content_type: str
    size_bytes: int | None
    status: VideoStatus
    duration_seconds: float | None
    source_width: int | None
    source_height: int | None
    source_fps: float | None
    source_codec: str | None
    thumbnail_url: str | None = None
    poster_url: str | None = None
    sprite_url: str | None = None
    hls_url: str | None = Field(default=None, examples=["/media/streamforge/videos/…/master.m3u8"])
    dash_url: str | None = Field(
        default=None, examples=["/media/streamforge/videos/…/manifest.mpd"]
    )
    renditions: list[RenditionOut] = []
    latest_job: JobOut | None = None
    created_at: datetime
    updated_at: datetime


class JobCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"example": {"video_id": "6d1f5a2e-2b9c-4d2e-8f5a-0b1c2d3e4f50"}}
    )

    video_id: uuid.UUID
    renditions: list[str] | None = Field(
        default=None,
        description="Subset of the ladder to encode. Defaults to every rung up to the source size.",
        examples=[["360p", "720p"]],
    )
    segment_duration: int | None = Field(default=None, ge=1, le=20, examples=[4])


class PresignRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=512, examples=["holiday.mp4"])
    content_type: str = Field(examples=["video/mp4"])
    size_bytes: int = Field(gt=0, examples=[734_003_200])
    title: str | None = Field(default=None, max_length=255)


class PresignedPartOut(BaseModel):
    part_number: int
    url: str


class PresignResponse(BaseModel):
    video_id: uuid.UUID
    key: str
    upload_id: str
    part_size: int
    parts: list[PresignedPartOut]


class CompletedPart(BaseModel):
    part_number: int = Field(ge=1, le=10_000)
    etag: str


class CompleteRequest(BaseModel):
    video_id: uuid.UUID
    parts: list[CompletedPart] = Field(min_length=1)


class HealthOut(BaseModel):
    status: str = Field(examples=["ok"])


class ReadyOut(BaseModel):
    status: str
    checks: dict[str, str]


class NetworkPreset(BaseModel):
    id: str
    label: str
    kbps: int | None
    latency_ms: int


class NetworkProfileOut(BaseModel):
    enabled: bool
    active: str
    presets: list[NetworkPreset]


class NetworkProfileIn(BaseModel):
    preset: str = Field(examples=["3g"])
