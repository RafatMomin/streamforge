from itertools import pairwise

import pytest

from app.core.errors import InvalidTransitionError
from app.domain.states import (
    ACTIVE_STATES,
    TERMINAL_STATES,
    JobStatus,
    assert_transition,
    can_transition,
)

HAPPY_PATH = [
    JobStatus.QUEUED,
    JobStatus.PROBING,
    JobStatus.TRANSCODING,
    JobStatus.PACKAGING,
    JobStatus.UPLOADING,
    JobStatus.READY,
]


def test_happy_path_is_allowed_in_order():
    for current, nxt in pairwise(HAPPY_PATH):
        assert can_transition(current, nxt)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (JobStatus.QUEUED, JobStatus.TRANSCODING),  # cannot skip probing
        (JobStatus.PROBING, JobStatus.READY),
        (JobStatus.TRANSCODING, JobStatus.PROBING),  # no going backwards
        (JobStatus.UPLOADING, JobStatus.QUEUED),
    ],
)
def test_skips_and_backwards_moves_are_rejected(current, target):
    assert not can_transition(current, target)
    with pytest.raises(InvalidTransitionError) as exc:
        assert_transition(current, target)
    assert exc.value.details == {"from": current.value, "to": target.value}


@pytest.mark.parametrize("state", sorted(ACTIVE_STATES))
def test_every_active_state_can_fail_or_be_cancelled(state):
    assert can_transition(state, JobStatus.FAILED)
    assert can_transition(state, JobStatus.CANCELLED)


def test_ready_is_terminal_and_final():
    assert JobStatus.READY in TERMINAL_STATES
    assert not any(can_transition(JobStatus.READY, s) for s in JobStatus)


@pytest.mark.parametrize("state", [JobStatus.FAILED, JobStatus.CANCELLED])
def test_failed_and_cancelled_only_go_back_to_queued(state):
    allowed = {s for s in JobStatus if can_transition(state, s)}
    assert allowed == {JobStatus.QUEUED}


def test_terminal_states_cannot_be_cancelled():
    for state in TERMINAL_STATES:
        assert not can_transition(state, JobStatus.CANCELLED)
