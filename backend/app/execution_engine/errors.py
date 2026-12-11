"""Typed exceptions for the Execution Engine (Phase B).

Mirrors the Dataset Manager convention: a closed ``str`` enum of error codes, a
base exception carrying a message and structured details, and a total projection
onto the shared ``APIError`` schema.

An execution failure never raises out of :meth:`ExperimentExecutor.execute`. The
exceptions here are raised *inside* the pipeline and are converted at the
orchestration boundary into a populated ``ExecutionResult`` with
``status="failed"`` and ``error=<APIError>``.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from backend.app.schemas.common import APIError


class ExecutionErrorCode(str, Enum):
    """Machine-readable identifiers for Execution Engine failures.

    The prefixes carry meaning:

    * ``SPEC_*``      -- the experiment specification was unusable.
    * ``REQUIREMENT_*`` -- a dataset requirement entry was malformed.
    * ``DATASET_*``   -- the dataset could not be resolved or failed the gate.
    * ``WORKSPACE_*`` -- the execution workspace could not be created or verified.
    * ``RUNNER_*``    -- the runner misbehaved or reported failure.
    * ``EXECUTION_*`` -- timeout, cancellation or unexpected internal failure.
    """

    # Specification
    SPEC_INVALID = "SPEC_INVALID"
    SPEC_NOT_VALIDATED = "SPEC_NOT_VALIDATED"

    # Dataset requirements
    REQUIREMENT_MALFORMED = "REQUIREMENT_MALFORMED"
    REQUIREMENT_COLUMN_ABSENT = "REQUIREMENT_COLUMN_ABSENT"

    # Dataset resolution and gating
    DATASET_NOT_REGISTERED = "DATASET_NOT_REGISTERED"
    DATASET_UNAVAILABLE = "DATASET_UNAVAILABLE"
    DATASET_VALIDATION_FAILED = "DATASET_VALIDATION_FAILED"

    # Workspace
    WORKSPACE_INVALID_ID = "WORKSPACE_INVALID_ID"
    WORKSPACE_ALREADY_EXISTS = "WORKSPACE_ALREADY_EXISTS"
    WORKSPACE_CREATION_FAILED = "WORKSPACE_CREATION_FAILED"
    WORKSPACE_CONTAINMENT_VIOLATION = "WORKSPACE_CONTAINMENT_VIOLATION"
    WORKSPACE_CLEANUP_FAILED = "WORKSPACE_CLEANUP_FAILED"

    # Runner
    RUNNER_NOT_AVAILABLE = "RUNNER_NOT_AVAILABLE"
    RUNNER_PREPARATION_FAILED = "RUNNER_PREPARATION_FAILED"
    RUNNER_EXECUTION_FAILED = "RUNNER_EXECUTION_FAILED"
    RUNNER_PROTOCOL_VIOLATION = "RUNNER_PROTOCOL_VIOLATION"

    # Execution-level
    EXECUTION_TIMEOUT = "EXECUTION_TIMEOUT"
    EXECUTION_CANCELLED = "EXECUTION_CANCELLED"
    EXECUTION_INTERNAL_ERROR = "EXECUTION_INTERNAL_ERROR"

    # Persistence (never fails the primary result)
    RESULT_SNAPSHOT_FAILED = "RESULT_SNAPSHOT_FAILED"


class ExecutionEngineError(Exception):
    """Base class for all Execution Engine exceptions.

    Attributes:
        error_code: Closed-vocabulary identifier.
        message: Human-readable description.
        details: Structured context, always JSON-serialisable.
        stage: Orchestration stage that raised, when known.
    """

    error_code: ExecutionErrorCode = ExecutionErrorCode.EXECUTION_INTERNAL_ERROR

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        stage: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = dict(details or {})
        self.stage = stage

    def to_api_error(self, *, execution_id: str | None = None) -> APIError:
        """Project this exception onto the shared ``APIError`` schema.

        ``stage`` and ``execution_id`` are merged into ``details`` so that the
        failure is traceable without parsing the message. ``request_id`` is
        always ``None``: the Execution Engine is not the HTTP layer.
        """

        details = dict(self.details)
        if self.stage is not None:
            details.setdefault("stage", self.stage)
        if execution_id is not None:
            details.setdefault("execution_id", execution_id)
        return APIError(
            error_code=self.error_code.value,
            message=self.message,
            details=details or None,
            request_id=None,
        )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"{type(self).__name__}({self.error_code.value}, {self.message!r})"


# -- specification ----------------------------------------------------------


class SpecificationError(ExecutionEngineError):
    """The experiment specification cannot be executed."""

    error_code = ExecutionErrorCode.SPEC_INVALID


class SpecificationNotValidatedError(SpecificationError):
    """The specification's ``validation_status`` is not ``validated``."""

    error_code = ExecutionErrorCode.SPEC_NOT_VALIDATED


# -- requirements -----------------------------------------------------------


class RequirementError(ExecutionEngineError):
    """A dataset requirement entry is malformed or unsatisfiable."""

    error_code = ExecutionErrorCode.REQUIREMENT_MALFORMED


# -- datasets ---------------------------------------------------------------


class DatasetResolutionError(ExecutionEngineError):
    """A required dataset could not be resolved through the Dataset Manager."""

    error_code = ExecutionErrorCode.DATASET_UNAVAILABLE


class DatasetNotRegisteredError(DatasetResolutionError):
    """The requirement names a dataset id that is not in the registry."""

    error_code = ExecutionErrorCode.DATASET_NOT_REGISTERED


class DatasetGateRejectedError(DatasetResolutionError):
    """The dataset inspection produced ERROR-severity issues."""

    error_code = ExecutionErrorCode.DATASET_VALIDATION_FAILED


# -- workspace --------------------------------------------------------------


class WorkspaceError(ExecutionEngineError):
    """The execution workspace could not be created or verified."""

    error_code = ExecutionErrorCode.WORKSPACE_CREATION_FAILED


class WorkspaceIdError(WorkspaceError):
    """The execution id is not acceptable as a workspace directory name."""

    error_code = ExecutionErrorCode.WORKSPACE_INVALID_ID


class WorkspaceExistsError(WorkspaceError, FileExistsError):
    """A workspace already exists for this execution id. Never reused."""

    error_code = ExecutionErrorCode.WORKSPACE_ALREADY_EXISTS


class WorkspaceContainmentError(WorkspaceError):
    """A workspace path resolved outside its permitted root."""

    error_code = ExecutionErrorCode.WORKSPACE_CONTAINMENT_VIOLATION


# -- runner -----------------------------------------------------------------


class RunnerError(ExecutionEngineError):
    """Base class for runner-related failures."""

    error_code = ExecutionErrorCode.RUNNER_EXECUTION_FAILED


class RunnerNotFoundError(RunnerError):
    """No runner is registered under the requested id."""

    error_code = ExecutionErrorCode.RUNNER_NOT_AVAILABLE


class RunnerPreparationError(RunnerError):
    """``runner.prepare()`` failed. The execution never reached ``running``."""

    error_code = ExecutionErrorCode.RUNNER_PREPARATION_FAILED


class RunnerExecutionError(RunnerError):
    """``runner.run()`` reported failure."""

    error_code = ExecutionErrorCode.RUNNER_EXECUTION_FAILED


class RunnerProtocolError(RunnerError):
    """The runner violated the contract, e.g. an escaping artifact path."""

    error_code = ExecutionErrorCode.RUNNER_PROTOCOL_VIOLATION


# -- execution-level --------------------------------------------------------


class ExecutionTimeoutError(ExecutionEngineError):
    """The runtime budget elapsed."""

    error_code = ExecutionErrorCode.EXECUTION_TIMEOUT


class ExecutionCancelledError(ExecutionEngineError):
    """The execution was cancelled before it reached a terminal success."""

    error_code = ExecutionErrorCode.EXECUTION_CANCELLED


__all__ = [
    "DatasetGateRejectedError",
    "DatasetNotRegisteredError",
    "DatasetResolutionError",
    "ExecutionCancelledError",
    "ExecutionEngineError",
    "ExecutionErrorCode",
    "ExecutionTimeoutError",
    "RequirementError",
    "RunnerError",
    "RunnerExecutionError",
    "RunnerNotFoundError",
    "RunnerPreparationError",
    "RunnerProtocolError",
    "SpecificationError",
    "SpecificationNotValidatedError",
    "WorkspaceContainmentError",
    "WorkspaceError",
    "WorkspaceExistsError",
    "WorkspaceIdError",
]
