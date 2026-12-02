"""The transcoding pipeline: probe -> transcode+segment -> package -> upload -> ready.

Kept free of Celery so it can be unit/integration tested by calling ``run_job`` directly.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.states import ACTIVE_STATES, JobStatus, VideoStatus, assert_transition
from app.models import EncodingJob, Rendition, Video, utcnow
from app.services import keys
from app.services.ffmpeg import (
    EncodeSpec,
    FFmpegCancelled,
    FFmpegError,
    build_encode_command,
    build_sprite_command,
    build_thumbnail_command,
    run_ffmpeg,
)
from app.services.ladder import LadderError, select_renditions
from app.services.packaging import finalize_package
from app.services.probe import ProbeError, probe
from app.storage import ObjectStorage, StorageError

logger = logging.getLogger(__name__)

# Share of overall progress allotted to each stage.
_STAGE_RANGES = {
    JobStatus.PROBING: (0.0, 3.0),
    JobStatus.TRANSCODING: (3.0, 85.0),
    JobStatus.PACKAGING: (85.0, 90.0),
    JobStatus.UPLOADING: (90.0, 100.0),
}


class PermanentJobError(Exception):
    """Bad input or deterministic failure: do not retry."""


class TransientJobError(Exception):
    """Infrastructure hiccup (storage, network): safe to retry."""


class JobCancelled(Exception):
    pass


class JobGone(Exception):
    """The job or its video was deleted while processing."""


@dataclass
class JobContext:
    session: Session
    job_id: uuid.UUID
    settings: Settings
    storage: ObjectStorage
    _last_flush: float = 0.0
    _last_pct: float = -1.0

    def job(self) -> EncodingJob:
        # Flush first: expire_all() would otherwise silently discard pending changes.
        self.session.flush()
        self.session.expire_all()
        job = self.session.get(EncodingJob, self.job_id)
        if job is None:
            raise JobGone(str(self.job_id))
        return job

    def transition(self, target: JobStatus, **fields: Any) -> EncodingJob:
        job = self.job()
        if job.status == JobStatus.CANCELLED and target != JobStatus.CANCELLED:
            raise JobCancelled(str(self.job_id))
        assert_transition(job.status, target)
        job.status = target
        job.current_stage = target.value.lower()
        if target in _STAGE_RANGES:
            job.progress = _STAGE_RANGES[target][0]
        for k, v in fields.items():
            setattr(job, k, v)
        self.session.commit()
        logger.info("job stage", extra={"stage": target.value})
        return job

    def stage_progress(self, stage: JobStatus, pct: float, *, force: bool = False) -> None:
        lo, hi = _STAGE_RANGES[stage]
        overall = round(lo + (hi - lo) * pct / 100.0, 1)
        now = time.monotonic()
        if not force and (now - self._last_flush < 1.0 or overall - self._last_pct < 0.5):
            return
        self._last_flush, self._last_pct = now, overall
        job = self.session.get(EncodingJob, self.job_id)
        if job is not None and job.status == stage:
            job.progress = overall
            self.session.commit()

    def is_cancelled(self) -> bool:
        status = self.session.execute(
            select(EncodingJob.status).where(EncodingJob.id == self.job_id)
        ).scalar_one_or_none()
        self.session.commit()  # end the read transaction so we see fresh data next time
        return status is None or status == JobStatus.CANCELLED


def run_job(
    session: Session,
    job_id: uuid.UUID,
    settings: Settings,
    storage: ObjectStorage,
    *,
    work_root: str | None = None,
) -> dict[str, Any]:
    """Run one encoding job to completion. Returns metrics. Raises Transient/Permanent errors
    after recording them on the job."""
    ctx = JobContext(session, job_id, settings, storage)
    job = ctx.job()
    if job.status not in ACTIVE_STATES:
        logger.info("job not runnable, skipping", extra={"status": job.status.value})
        return {}
    if job.status != JobStatus.QUEUED:
        # Redelivered after a worker crash mid-run: restart the pipeline from the top.
        logger.warning("job redelivered mid-pipeline, restarting", extra={"was": job.status.value})
        job.status = JobStatus.FAILED
        session.commit()
        ctx.transition(JobStatus.QUEUED)

    work_dir = Path(tempfile.mkdtemp(prefix=f"sf-{job_id}-", dir=work_root or settings.work_dir))
    t0 = time.monotonic()
    try:
        return _run(ctx, work_dir, t0)
    except JobCancelled:
        logger.info("job cancelled")
        return {}
    except JobGone:
        # Video deletion already removed everything under videos/{id}/; nothing left to clean.
        logger.info("job or video deleted during processing")
        session.rollback()
        return {}
    except (ProbeError, LadderError, FFmpegError, FileNotFoundError) as exc:
        tail = getattr(exc, "stderr_tail", "")
        _fail(ctx, str(exc), tail)
        raise PermanentJobError(str(exc)) from exc
    except StorageError as exc:
        _fail(ctx, f"Storage error: {exc}")
        raise TransientJobError(str(exc)) from exc
    except Exception as exc:
        logger.exception("unexpected pipeline error")
        _fail(ctx, f"Unexpected error: {type(exc).__name__}: {exc}")
        raise
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _run(ctx: JobContext, work_dir: Path, t0: float) -> dict[str, Any]:
    s, st = ctx.settings, ctx.storage
    job = ctx.transition(JobStatus.PROBING, started_at=utcnow(), error_message=None)
    video = ctx.session.get(Video, job.video_id)
    if video is None:
        raise JobGone(str(job.video_id))
    video.status = VideoStatus.PROCESSING
    ctx.session.commit()

    # ---- PROBING ---------------------------------------------------------------------
    source_path = work_dir / ("source" + Path(video.source_key).suffix)
    t_dl = time.monotonic()
    st.download_file(video.source_key, source_path)
    download_s = time.monotonic() - t_dl
    info = probe(str(source_path), s.ffprobe_binary)
    video.duration_seconds = round(info.duration, 3)
    video.source_width, video.source_height = info.width, info.height
    video.source_fps, video.source_codec = info.fps, info.video_codec
    ctx.session.commit()
    rungs = select_renditions(info.width, info.height, job.requested_renditions)

    # ---- TRANSCODING (single decode pass + DASH/HLS segmenting) ----------------------
    ctx.transition(JobStatus.TRANSCODING)
    out_dir = work_dir / "cmaf"
    out_dir.mkdir()
    spec = EncodeSpec(
        input_path=str(source_path),
        output_dir=str(out_dir),
        rungs=rungs,
        source_width=info.width,
        source_height=info.height,
        fps=info.fps,
        has_audio=info.has_audio,
        segment_duration=job.segment_duration,
        preset=s.ffmpeg_preset,
        threads=s.ffmpeg_threads,
    )
    timeout = max(s.ffmpeg_timeout_min_seconds, info.duration * s.ffmpeg_timeout_factor)
    try:
        encode_s = run_ffmpeg(
            build_encode_command(spec, s.ffmpeg_binary),
            duration=info.duration,
            timeout=timeout,
            on_progress=lambda pct: ctx.stage_progress(JobStatus.TRANSCODING, pct),
            should_cancel=ctx.is_cancelled,
        )
    except FFmpegCancelled as exc:
        raise JobCancelled(str(ctx.job_id)) from exc

    # ---- PACKAGING (playlist fix-ups, thumbnails, sprite) ----------------------------
    ctx.transition(JobStatus.PACKAGING)
    t_pkg = time.monotonic()
    packaged = finalize_package(out_dir, rungs, info.width, info.height, info.has_audio)
    images = work_dir / "images"
    images.mkdir()
    at = min(max(info.duration * 0.1, 0.0), max(info.duration - 0.5, 0.0))
    for name, width in (("thumbnail.jpg", 480), ("poster.jpg", 1280)):
        run_ffmpeg(
            build_thumbnail_command(
                str(source_path), str(images / name), at, width, s.ffmpeg_binary
            ),
            timeout=120,
        )
    ctx.stage_progress(JobStatus.PACKAGING, 50, force=True)
    run_ffmpeg(
        build_sprite_command(
            str(source_path),
            str(images / "sprite.jpg"),
            info.duration,
            ffmpeg_binary=s.ffmpeg_binary,
        ),
        timeout=max(120.0, info.duration * 2),
    )
    package_s = time.monotonic() - t_pkg

    # ---- UPLOADING -------------------------------------------------------------------
    ctx.transition(JobStatus.UPLOADING)
    t_up = time.monotonic()
    vid = video.id
    st.delete_prefix(keys.package_prefix(vid))  # clean slate on retries
    files = sorted(p for p in out_dir.iterdir() if p.is_file())
    output_bytes = sum(p.stat().st_size for p in files)
    for i, path in enumerate(files, 1):
        if i % 25 == 0 and ctx.is_cancelled():
            raise JobCancelled(str(ctx.job_id))
        st.upload_file(path, keys.package_prefix(vid) + path.name)
        ctx.stage_progress(JobStatus.UPLOADING, i / len(files) * 95)
    for name in ("thumbnail.jpg", "poster.jpg", "sprite.jpg"):
        st.upload_file(images / name, keys.image_key(vid, name))
    upload_s = time.monotonic() - t_up

    # ---- READY -----------------------------------------------------------------------
    total_s = time.monotonic() - t0
    codec_by_name = _codecs_from_master(out_dir / "master.m3u8")
    metrics = {
        "download_seconds": round(download_s, 2),
        "encode_seconds": round(encode_s, 2),
        "package_seconds": round(package_s, 2),
        "upload_seconds": round(upload_s, 2),
        "total_seconds": round(total_s, 2),
        "source_duration_seconds": round(info.duration, 3),
        "encode_speed_x_realtime": round(info.duration / encode_s, 2) if encode_s else None,
        "renditions": [r.name for r in rungs],
        "segment_duration": job.segment_duration,
        "segments": sum(p.segment_count for p in packaged),
        "output_files": len(files),
        "output_bytes": output_bytes,
        "ffmpeg_preset": s.ffmpeg_preset,
    }

    ctx.session.execute(delete(Rendition).where(Rendition.video_id == vid))
    for p in packaged:
        ctx.session.add(
            Rendition(
                video_id=vid,
                name=p.rung.name,
                width=p.width,
                height=p.height,
                video_bitrate=p.rung.video_bitrate,
                audio_bitrate=p.rung.audio_bitrate if info.has_audio else 0,
                codec=codec_by_name.get(p.rung.name, "avc1"),
                segment_count=p.segment_count,
            )
        )
    video = ctx.session.get(Video, vid)
    if video is None:
        raise JobGone(str(vid))
    video.hls_master_key = keys.hls_master_key(vid)
    video.dash_manifest_key = keys.dash_manifest_key(vid)
    video.thumbnail_key = keys.image_key(vid, "thumbnail.jpg")
    video.poster_key = keys.image_key(vid, "poster.jpg")
    video.sprite_key = keys.image_key(vid, "sprite.jpg")
    video.status = VideoStatus.READY
    ctx.transition(JobStatus.READY, progress=100.0, finished_at=utcnow(), metrics=metrics)
    logger.info("job ready", extra={"metrics": metrics})
    return metrics


def _codecs_from_master(master: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in master.read_text(encoding="utf-8").splitlines():
        if line.startswith("#EXT-X-STREAM-INF") and 'NAME="' in line and 'CODECS="' in line:
            name = line.split('NAME="', 1)[1].split('"', 1)[0]
            codec = line.split('CODECS="', 1)[1].split('"', 1)[0].split(",")[0]
            out[name] = codec
    return out


def _fail(ctx: JobContext, message: str, stderr_tail: str = "") -> None:
    try:
        ctx.session.rollback()
        job = ctx.session.get(EncodingJob, ctx.job_id)
        if job is None or job.status not in ACTIVE_STATES:
            return
        full = message + (f"\n--- ffmpeg stderr (tail) ---\n{stderr_tail}" if stderr_tail else "")
        job.status = JobStatus.FAILED
        job.current_stage = "failed"
        job.error_message = full[:8000]
        job.finished_at = utcnow()
        video = ctx.session.get(Video, job.video_id)
        if video is not None:
            video.status = VideoStatus.READY if video.hls_master_key else VideoStatus.FAILED
        ctx.session.commit()
    except Exception:
        logger.exception("could not record job failure")


def reap_stale_jobs(
    session: Session, timeout_seconds: int, now_fn: Callable[[], Any] = utcnow
) -> int:
    """Fail jobs stuck in an in-progress stage with no progress update for too long.

    QUEUED jobs are left alone: they are safely held by the broker until a worker is free.
    """
    from datetime import timedelta

    cutoff = now_fn() - timedelta(seconds=timeout_seconds)
    in_flight = [s for s in ACTIVE_STATES if s != JobStatus.QUEUED]
    stale = (
        session.execute(
            select(EncodingJob).where(
                EncodingJob.status.in_(in_flight), EncodingJob.updated_at < cutoff
            )
        )
        .scalars()
        .all()
    )
    for job in stale:
        job.status = JobStatus.FAILED
        job.current_stage = "failed"
        job.error_message = (
            f"Worker stopped responding (no progress for {timeout_seconds}s); job reaped. "
            "Use retry to run it again."
        )
        job.finished_at = now_fn()
        video = session.get(Video, job.video_id)
        if video is not None:
            video.status = VideoStatus.READY if video.hls_master_key else VideoStatus.FAILED
    session.commit()
    return len(stale)
