"""Execution lifecycle state machine (Phase B).

The six states are fixed by the shared ``ExecutionResult`` schema. This module
adds no new states; it only defines which transitions are legal, who owns the
timestamps, and the invariants that must hold before a result is returned.

Design notes
------------
* **Terminal states are absorbing.** ``completed``, ``failed`` and ``cancelled``
  have no outgoing edges. A retry creates a new ``execution_id``; it never
  revives an existing record.
* **Timestamps are written once.** ``started_at`` is set entering ``preparing``;
  ``completed_at`` entering any terminal state. Neither is ever moved.
* **Cancellation is not a failure.** ``cancelled`` carries ``error=None`` and is
  reachable from every non-terminal state, but not from a terminal one. A
  cancellation observed after a confirmed success is therefore discarded.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from backend.app.execution_engine.vocabulary import (
    EXECUTION_STATES,
    TERMINAL_STATES,
)

#: Legal edges. Every key is a state, every value the set of states reachable
#: from it in a single step.
_ALLOWED: dict[str, frozenset[str]] = {
    "queued": frozenset({"preparing", "cancelled", "failed"}),
    "preparing": frozenset({"running", "cancelled", "failed"}),
    "running": frozenset({"completed", "failed", "cancelled"}),
    "completed": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}


class InvalidTransitionError(RuntimeError):
    """Raised when a lifecycle transition is not permitted.

    This signals a programming error in the orchestrator, not a bad user input:
    the public API surfaces failures as ``ExecutionResult`` objects, so reaching
    this exception means an internal invariant was broken.
    """

    def __init__(self, source: str, target: str) -> None:
        self.source = source
        self.target = target
        super().__init__(
            f"Illegal execution transition {source!r} -> {target!r}. "
            f"Allowed from {source!r}: {sorted(_ALLOWED.get(source, frozenset())) or 'none (terminal)'}."
        )


def is_terminal(state: str) -> bool:
    """Whether ``state`` is a terminal execution state."""

    return state in TERMINAL_STATES


def allowed_transitions(state: str) -> frozenset[str]:
    """Return the states reachable from ``state`` in one step."""

    if state not in _ALLOWED:
        raise ValueError(f"Unknown execution state {state!r}.")
    return _ALLOWED[state]


def can_transition(source: str, target: str) -> bool:
    """Whether ``source -> target`` is a legal single step."""

    if source not in _ALLOWED or target not in EXECUTION_STATES:
        return False
    return target in _ALLOWED[source]


def _utc_now() -> datetime:
    """Timezone-aware current time. Never naive."""

    return datetime.now(timezone.utc)


@dataclass
class ExecutionLifecycle:
    """Mutable lifecycle bookkeeping for one execution.

    Holds the current state plus the two timestamps and enforces the transition
    table. Runtime measurement is deliberately *not* here: the orchestrator owns
    ``time.monotonic()`` (see :mod:`~backend.app.execution_engine.observability`).
    """

    execution_id: str
    state: str = "queued"
    started_at: datetime | None = None
    completed_at: datetime | None = None
    history: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.state not in EXECUTION_STATES:
            raise ValueError(f"Unknown execution state {self.state!r}.")
        self.history = [self.state]

    # -- transitions --------------------------------------------------------

    def transition(self, target: str) -> None:
        """Move to ``target``, updating timestamps.

        Raises:
            InvalidTransitionError: if the edge is not in the transition table.
        """

        if not can_transition(self.state, target):
            raise InvalidTransitionError(self.state, target)

        if target == "preparing" and self.started_at is None:
            self.started_at = _utc_now()
        if target in TERMINAL_STATES and self.completed_at is None:
            self.completed_at = _utc_now()

        self.state = target
        self.history.append(target)

    def fail(self) -> None:
        """Convenience: move to ``failed`` if still non-terminal."""

        if not is_terminal(self.state):
            self.transition("failed")

    def cancel(self) -> bool:
        """Attempt cancellation. Returns ``False`` if already terminal.

        A ``False`` result means the cancellation arrived after the execution
        reached a terminal state and was therefore discarded; the primary
        outcome must be preserved unchanged.
        """

        if is_terminal(self.state):
            return False
        self.transition("cancelled")
        return True

    # -- invariants ---------------------------------------------------------

    def assert_consistent(self, *, has_error: bool) -> None:
        """Verify the invariants expected of a finished execution.

        Rules:

        * A terminal state always has ``completed_at``.
        * ``started_at`` is set if and only if the lifecycle ever left ``queued``.
        * ``completed`` and ``cancelled`` carry no error; ``failed`` always does.
        * A non-terminal state carries no error.

        Raises:
            AssertionError: if any rule is violated. This guards against
                shipping a contradictory result rather than repairing one.
        """

        if is_terminal(self.state) and self.completed_at is None:
            raise AssertionError(
                f"Terminal state {self.state!r} must have completed_at."
            )
        # `started_at` marks entry to `preparing`. A validation failure that never
        # left `queued` therefore legitimately has `started_at is None`.
        entered_preparing = "preparing" in self.history
        if entered_preparing and self.started_at is None:
            raise AssertionError("started_at must be set once the execution entered 'preparing'.")
        if not entered_preparing and self.started_at is not None:
            raise AssertionError(
                "started_at must stay None when the execution never entered 'preparing'."
            )
        if not is_terminal(self.state) and has_error:
            raise AssertionError(
                f"Non-terminal state {self.state!r} must not carry an error."
            )
        if self.state in {"completed", "cancelled"} and has_error:
            raise AssertionError(f"State {self.state!r} must not carry an error.")
        if self.state == "failed" and not has_error:
            raise AssertionError("State 'failed' must carry an error.")


__all__ = [
    "ExecutionLifecycle",
    "InvalidTransitionError",
    "allowed_transitions",
    "can_transition",
    "is_terminal",
]
