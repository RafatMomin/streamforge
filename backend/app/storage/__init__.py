"""S3-compatible object storage. The same code talks to AWS S3 and SeaweedFS (local dev); only
env vars differ."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, TypeVar

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError, EndpointConnectionError

from app.core.config import Settings, get_settings
from app.services.keys import object_headers

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

logger = logging.getLogger(__name__)
T = TypeVar("T")


class StorageError(Exception):
    """Transient or unexpected storage failure (safe to retry)."""


@dataclass(frozen=True, slots=True)
class PresignedPart:
    part_number: int
    url: str


def with_retries(
    fn: Callable[[], T], *, attempts: int = 4, base_delay: float = 0.5, what: str = "storage op"
) -> T:
    """Exponential backoff for transient storage/network errors."""
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except (EndpointConnectionError, BotoCoreError, ClientError) as exc:
            if isinstance(exc, ClientError):
                code = exc.response.get("Error", {}).get("Code", "")
                status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
                retryable = status >= 500 or code in {"SlowDown", "RequestTimeout", "Throttling"}
                if not retryable:
                    raise
            if attempt == attempts:
                raise StorageError(f"{what} failed after {attempts} attempts: {exc}") from exc
            delay = base_delay * 2 ** (attempt - 1)
            logger.warning("retrying %s in %.1fs (attempt %d): %s", what, delay, attempt, exc)
            time.sleep(delay)
    raise AssertionError("unreachable")


class ObjectStorage:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.bucket = settings.s3_bucket
        cfg = Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"max_attempts": 3, "mode": "standard"},
        )
        common: dict[str, Any] = {
            "region_name": settings.s3_region,
            "aws_access_key_id": settings.aws_access_key_id,
            "aws_secret_access_key": settings.aws_secret_access_key,
            "config": cfg,
        }
        self.client: S3Client = boto3.client("s3", endpoint_url=settings.s3_endpoint_url, **common)
        # Presigned URLs embed the host in the signature, so they must be generated against the
        # endpoint the *browser* will call (e.g. localhost:8333 rather than seaweedfs:8333).
        public_endpoint = settings.s3_public_endpoint_url or settings.s3_endpoint_url
        self.presign_client: S3Client = boto3.client("s3", endpoint_url=public_endpoint, **common)

    # ---- bucket ------------------------------------------------------------------------
    def ensure_bucket(self) -> None:
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError:
            self.client.create_bucket(Bucket=self.bucket)

    def ping(self) -> None:
        self.client.head_bucket(Bucket=self.bucket)

    # ---- objects -----------------------------------------------------------------------
    def upload_fileobj(self, fileobj: IO[bytes], key: str, content_type: str) -> None:
        self.client.upload_fileobj(
            fileobj, self.bucket, key, ExtraArgs={"ContentType": content_type}
        )

    def upload_file(self, path: str | os.PathLike[str], key: str) -> None:
        content_type, cache_control = object_headers(str(path))
        with_retries(
            lambda: self.client.upload_file(
                str(path),
                self.bucket,
                key,
                ExtraArgs={"ContentType": content_type, "CacheControl": cache_control},
            ),
            what=f"upload {key}",
        )

    def upload_directory(self, directory: Path, prefix: str) -> int:
        count = 0
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                rel = path.relative_to(directory).as_posix()
                self.upload_file(path, f"{prefix.rstrip('/')}/{rel}")
                count += 1
        return count

    def download_file(self, key: str, dest: str | os.PathLike[str]) -> None:
        with_retries(
            lambda: self.client.download_file(self.bucket, key, str(dest)),
            what=f"download {key}",
        )

    def head(self, key: str) -> dict[str, Any]:
        return dict(self.client.head_object(Bucket=self.bucket, Key=key))

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

    def list_keys(self, prefix: str) -> Iterable[str]:
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                yield obj["Key"]

    def delete_prefix(self, prefix: str) -> int:
        keys = list(self.list_keys(prefix))
        for i in range(0, len(keys), 1000):
            batch = [{"Key": k} for k in keys[i : i + 1000]]
            self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": batch})  # type: ignore[typeddict-item]
        return len(keys)

    # ---- presigned multipart -----------------------------------------------------------
    def create_multipart_upload(self, key: str, content_type: str) -> str:
        resp = self.client.create_multipart_upload(
            Bucket=self.bucket, Key=key, ContentType=content_type
        )
        return resp["UploadId"]

    def presign_parts(self, key: str, upload_id: str, part_count: int) -> list[PresignedPart]:
        return [
            PresignedPart(
                n,
                self.presign_client.generate_presigned_url(
                    "upload_part",
                    Params={
                        "Bucket": self.bucket,
                        "Key": key,
                        "UploadId": upload_id,
                        "PartNumber": n,
                    },
                    ExpiresIn=self.settings.presign_expiry_seconds,
                ),
            )
            for n in range(1, part_count + 1)
        ]

    def complete_multipart_upload(
        self, key: str, upload_id: str, parts: list[tuple[int, str]]
    ) -> None:
        self.client.complete_multipart_upload(
            Bucket=self.bucket,
            Key=key,
            UploadId=upload_id,
            MultipartUpload={"Parts": [{"PartNumber": n, "ETag": e} for n, e in sorted(parts)]},
        )

    def abort_multipart_upload(self, key: str, upload_id: str) -> None:
        self.client.abort_multipart_upload(Bucket=self.bucket, Key=key, UploadId=upload_id)


@lru_cache
def get_storage() -> ObjectStorage:
    return ObjectStorage(get_settings())
