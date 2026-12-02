"""Application configuration, loaded entirely from environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # --- app ---
    app_name: str = "StreamForge"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = True
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:8080", "http://localhost:5173"]
    )

    # --- database ---
    database_url: str = "postgresql+asyncpg://streamforge:streamforge@localhost:5432/streamforge"

    # --- redis / celery ---
    redis_url: str = "redis://localhost:6379/0"

    # --- storage ---
    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_public_endpoint_url: str | None = None
    s3_bucket: str = "streamforge"
    s3_region: str = "us-east-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    media_public_base_url: str = "/media/streamforge"
    presign_expiry_seconds: int = 3600
    multipart_part_size_bytes: int = 16 * 1024 * 1024

    # --- uploads ---
    max_upload_bytes: int = 2 * 1024 * 1024 * 1024
    allowed_content_types: list[str] = Field(
        default_factory=lambda: [
            "video/mp4",
            "video/quicktime",
            "video/x-matroska",
            "video/webm",
            "video/x-msvideo",
            "video/mpeg",
        ]
    )
    upload_rate_limit_per_minute: int = 20

    # --- encoding ---
    segment_duration_seconds: int = Field(default=4, ge=1, le=20)
    ffmpeg_binary: str = "ffmpeg"
    ffprobe_binary: str = "ffprobe"
    ffmpeg_preset: str = "veryfast"
    ffmpeg_threads: int = 0
    ffmpeg_timeout_min_seconds: int = 600
    ffmpeg_timeout_factor: float = 10.0
    work_dir: str | None = None
    stale_job_timeout_seconds: int = 900
    job_max_retries: int = 3

    # --- network simulation (demo) ---
    toxiproxy_enabled: bool = False
    toxiproxy_url: str = "http://localhost:8474"
    toxiproxy_proxy_name: str = "media"

    @field_validator("s3_endpoint_url", "s3_public_endpoint_url", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        return None if v == "" else v

    @property
    def sync_database_url(self) -> str:
        """URL for the synchronous engine used by Celery workers."""
        url = self.database_url
        return (
            url.replace("+asyncpg", "+psycopg")
            .replace("+aiosqlite", "")
            .replace("postgresql://", "postgresql+psycopg://")
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
