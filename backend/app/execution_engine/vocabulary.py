"""Closed vocabularies for the Execution Engine (Phase B).

Every value here is either an existing shared-schema value or an internal
vocabulary that never leaves this module. In particular the six execution states
are the ones already fixed by ``backend/app/schemas/execution.py``; this module
does **not** add, rename or alias any of them.
"""

from __future__ import annotations

from enum import Enum

#: The six execution states, verbatim from the shared ``ExecutionResult`` schema.
#: Kept as a tuple so the lifecycle module can validate without importing Pydantic.
EXECUTION_STATES: tuple[str, ...] = (
    "queued",
    "preparing",
    "running",
    "completed",
    "failed",
    "cancelled",
)

#: States from which no further transition is possible.
TERMINAL_STATES: frozenset[str] = frozenset({"completed", "failed", "cancelled"})


class ExecutionMode(str, Enum):
    """How an execution was actually carried out.

    Phase B only ever produces ``MOCK``. The enum exists so that a future
    isolated backend cannot be confused with a mock run by a downstream consumer.
    """

    MOCK = "mock"


class RunnerKind(str, Enum):
    """Category of execution backend.

    Only ``DETERMINISTIC_MOCK`` is implemented in Phase B. ``SUBprocess``-like
    backends are deliberately absent: adding one requires the isolation work
    described in the module README, which Phase B does not provide.
    """

    DETERMINISTIC_MOCK = "deterministic-mock"


class RunnerStatus(str, Enum):
    """The four permitted runner outcomes.

    These are *runner* outcomes, not shared execution states. The orchestration
    layer maps each onto exactly one shared execution state; the mapping is
    total and is asserted by tests.
    """

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class FailureStage(str, Enum):
    """Which orchestration stage produced a failure.

    Recorded in ``APIError.details`` so a consumer can tell a preparation problem
    from a runtime problem without parsing message text.
    """

    VALIDATION = "validation"
    PREPARATION = "preparation"
    RUNNER_PREPARATION = "runner_preparation"
    RUNNING = "running"
    FINALISATION = "finalisation"


class DeviationCode(str, Enum):
    """Stable prefixes for the greppable deviation strings (decision D-3).

    A deviation is a plain string in the shared schema:

        "<code>:<subject>[:<detail>]"

    Examples::

        dataset:opsd_time_series:SOURCE_URL_MISSING
        roles:unresolved:jena_climate
        constraint:not_enforced:min_rows
        cleanup:failed:permission_denied
        snapshot:write_failed:write_failed_OSError

    ``<detail>`` is always a bounded, path-free reason code -- never exception
    text. See :mod:`backend.app.execution_engine.redaction`.

    Consumers must be able to ``str.startswith`` these values, so they are never
    reworded once released.
    """

    DATASET_ISSUE = "dataset"
    ROLES_UNRESOLVED = "roles"
    CONSTRAINT_NOT_ENFORCED = "constraint:not_enforced"
    CLEANUP_FAILED = "cleanup:failed"
    SNAPSHOT_WRITE_FAILED = "snapshot:write_failed"


__all__ = [
    "EXECUTION_STATES",
    "TERMINAL_STATES",
    "DeviationCode",
    "ExecutionMode",
    "FailureStage",
    "RunnerKind",
    "RunnerStatus",
]
