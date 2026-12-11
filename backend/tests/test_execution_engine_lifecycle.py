"""Lifecycle state-machine tests (Phase B).

These exercise the transition table directly: no workspace, no runner, no I/O.
"""

import pytest

from backend.app.execution_engine.lifecycle import (
    ExecutionLifecycle,
    InvalidTransitionError,
    allowed_transitions,
    can_transition,
    is_terminal,
)
from backend.app.execution_engine.vocabulary import EXECUTION_STATES, TERMINAL_STATES


# -- the transition table ---------------------------------------------------


def test_exactly_six_execution_states():
    """The vocabulary must match the shared schema exactly; no additions."""

    assert EXECUTION_STATES == (
        "queued",
        "preparing",
        "running",
        "completed",
        "failed",
        "cancelled",
    )


def test_terminal_states_are_the_three_expected():
    assert TERMINAL_STATES == frozenset({"completed", "failed", "cancelled"})


def test_valid_forward_transitions():
    assert can_transition("queued", "preparing")
    assert can_transition("preparing", "running")
    assert can_transition("running", "completed")


def test_cancellation_is_reachable_from_every_non_terminal_state():
    assert can_transition("queued", "cancelled")
    assert can_transition("preparing", "cancelled")
    assert can_transition("running", "cancelled")


def test_failure_is_reachable_from_every_non_terminal_state():
    assert can_transition("queued", "failed")
    assert can_transition("preparing", "failed")
    assert can_transition("running", "failed")


@pytest.mark.parametrize(
    "source,target",
    [
        ("queued", "running"),
        ("queued", "completed"),
        ("preparing", "completed"),
        ("preparing", "queued"),
        ("running", "preparing"),
        ("running", "queued"),
    ],
)
def test_forbidden_skips_and_regressions(source, target):
    """Skipping a stage or moving backwards is never allowed."""

    assert not can_transition(source, target)


@pytest.mark.parametrize(
    "terminal", ["completed", "failed", "cancelled"]
)
@pytest.mark.parametrize("target", EXECUTION_STATES)
def test_terminal_states_are_absorbing(terminal, target):
    """No transition out of a terminal state, to any state at all."""

    assert allowed_transitions(terminal) == frozenset()
    assert not can_transition(terminal, target)


def test_is_terminal_helper():
    assert is_terminal("completed")
    assert is_terminal("failed")
    assert is_terminal("cancelled")
    assert not is_terminal("running")
    assert not is_terminal("queued")


def test_unknown_state_rejected():
    assert not can_transition("nonsense", "running")
    with pytest.raises(ValueError):
        allowed_transitions("nonsense")


# -- instance behaviour -----------------------------------------------------


def test_new_lifecycle_starts_queued_without_timestamps():
    lifecycle = ExecutionLifecycle("run-001")

    assert lifecycle.state == "queued"
    assert lifecycle.started_at is None
    assert lifecycle.completed_at is None
    assert lifecycle.history == ["queued"]


def test_started_at_is_set_entering_preparing_only():
    lifecycle = ExecutionLifecycle("run-001")
    lifecycle.transition("preparing")

    assert lifecycle.started_at is not None
    assert lifecycle.started_at.tzinfo is not None, "timestamps must be timezone-aware"
    assert lifecycle.completed_at is None

    first_started = lifecycle.started_at
    lifecycle.transition("running")
    assert lifecycle.started_at == first_started, "started_at must never move"


def test_completed_at_is_set_on_every_terminal_state():
    """`completed` is only reachable from `running`; the other two from any stage."""

    paths = {
        "completed": ("preparing", "running"),
        "failed": ("preparing",),
        "cancelled": ("preparing",),
    }
    for terminal, prefix in paths.items():
        lifecycle = ExecutionLifecycle("run-002")
        for state in prefix:
            lifecycle.transition(state)
        lifecycle.transition(terminal)
        assert lifecycle.completed_at is not None
        assert lifecycle.completed_at.tzinfo is not None


def test_illegal_transition_raises():
    lifecycle = ExecutionLifecycle("run-003")

    with pytest.raises(InvalidTransitionError) as excinfo:
        lifecycle.transition("running")

    assert excinfo.value.source == "queued"
    assert excinfo.value.target == "running"


def test_cancel_returns_true_when_live_and_false_when_terminal():
    lifecycle = ExecutionLifecycle("run-004")
    lifecycle.transition("preparing")

    assert lifecycle.cancel() is True
    assert lifecycle.state == "cancelled"

    # A second cancellation (e.g. arriving after success) is discarded.
    assert lifecycle.cancel() is False
    assert lifecycle.state == "cancelled"


def test_cancel_after_success_does_not_change_state():
    lifecycle = ExecutionLifecycle("run-005")
    lifecycle.transition("preparing")
    lifecycle.transition("running")
    lifecycle.transition("completed")

    assert lifecycle.cancel() is False
    assert lifecycle.state == "completed"


def test_history_records_every_transition():
    lifecycle = ExecutionLifecycle("run-006")
    lifecycle.transition("preparing")
    lifecycle.transition("running")
    lifecycle.transition("completed")

    assert lifecycle.history == ["queued", "preparing", "running", "completed"]


# -- invariants -------------------------------------------------------------


def test_consistent_completed_result_passes():
    lifecycle = ExecutionLifecycle("run-007")
    lifecycle.transition("preparing")
    lifecycle.transition("running")
    lifecycle.transition("completed")

    lifecycle.assert_consistent(has_error=False)


def test_failed_state_requires_an_error():
    lifecycle = ExecutionLifecycle("run-008")
    lifecycle.transition("preparing")
    lifecycle.transition("failed")

    lifecycle.assert_consistent(has_error=True)
    with pytest.raises(AssertionError):
        lifecycle.assert_consistent(has_error=False)


def test_completed_state_must_not_carry_an_error():
    lifecycle = ExecutionLifecycle("run-009")
    lifecycle.transition("preparing")
    lifecycle.transition("running")
    lifecycle.transition("completed")

    with pytest.raises(AssertionError):
        lifecycle.assert_consistent(has_error=True)


def test_cancelled_state_must_not_carry_an_error():
    lifecycle = ExecutionLifecycle("run-010")
    lifecycle.transition("preparing")
    lifecycle.transition("cancelled")

    lifecycle.assert_consistent(has_error=False)
    with pytest.raises(AssertionError):
        lifecycle.assert_consistent(has_error=True)


def test_queued_failure_legitimately_has_no_started_at():
    """A validation failure never leaves `queued`, so started_at stays None."""

    lifecycle = ExecutionLifecycle("run-011")
    lifecycle.transition("failed")

    assert lifecycle.started_at is None
    assert lifecycle.completed_at is not None
    lifecycle.assert_consistent(has_error=True)
