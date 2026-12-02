"""Job and video status enums plus the single source of truth for job state transitions.

QUEUED -> PROBING -> TRANSCODING -> PACKAGING -> UPLOADING -> READY
   any active state -> FAILED | CANCELLED
   FAILED | CANCELLED -> QUEUED   (retry)
"""

from __future__ import annotations

from enum import StrEnum
from itertools import pairwise


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    PROBING = "PROBING"
    TRANSCODING = "TRANSCODING"
    PACKAGING = "PACKAGING"
    UPLOADING = "UPLOADING"
    READY = "READY"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class VideoStatus(StrEnum):
    UPLOADING = "UPLOADING"  # presigned multipart upload in progress
    UPLOADED = "UPLOADED"  # raw file in storage, not yet processed
    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"


_PIPELINE = [
    JobStatus.QUEUED,
    JobStatus.PROBING,
    JobStatus.TRANSCODING,
    JobStatus.PACKAGING,
    JobStatus.UPLOADING,
    JobStatus.READY,
]

ACTIVE_STATES: frozenset[JobStatus] = frozenset(_PIPELINE[:-1])
TERMINAL_STATES: frozenset[JobStatus] = frozenset(
    {JobStatus.READY, JobStatus.FAILED, JobStatus.CANCELLED}
)
RETRYABLE_STATES: frozenset[JobStatus] = frozenset({JobStatus.FAILED, JobStatus.CANCELLED})


def _build_transitions() -> dict[JobStatus, frozenset[JobStatus]]:
    table: dict[JobStatus, set[JobStatus]] = {s: set() for s in JobStatus}
    for current, nxt in pairwise(_PIPELINE):
        table[current].add(nxt)
    for s in ACTIVE_STATES:
        table[s] |= {JobStatus.FAILED, JobStatus.CANCELLED}
    for s in RETRYABLE_STATES:
        table[s].add(JobStatus.QUEUED)
    return {k: frozenset(v) for k, v in table.items()}


TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = _build_transitions()


def can_transition(current: JobStatus, target: JobStatus) -> bool:
    return target in TRANSITIONS[current]


def assert_transition(current: JobStatus, target: JobStatus) -> None:
    # Imported lazily so the domain module stays free of web-framework deps at import time.
    from app.core.errors import InvalidTransitionError

    if not can_transition(current, target):
        raise InvalidTransitionError(
            f"Cannot move job from {current} to {target}",
            details={"from": current.value, "to": target.value},
        )
