"""SciForge Execution Engine (Division 2, Phase B).

Phase B scope: the execution lifecycle, provisional dataset requirement
resolution, the Dataset Manager inspection gate, workspace and path containment,
a runner protocol with one deterministic mock backend, typed errors mapped onto
``APIError``, structured logging, runtime measurement, a bounded development-only
record store and a best-effort result snapshot.

**What Phase B does not do.** It executes no generated code, starts no subprocess,
builds no sandbox, trains no model, estimates no resources, keeps no experiment
history, evaluates nothing and exposes no API routes. Mock completion proves the
orchestration plumbing works; it does **not** demonstrate model training,
scientific reproduction or dataset readiness.

Typical use::

    from backend.app.execution_engine import ExperimentExecutor, ExecutionSettings

    executor = ExperimentExecutor(dataset_manager, ExecutionSettings())
    result = executor.execute(spec, execution_id="run-0001")
    # result.status in {"completed", "failed", "cancelled"}

Nothing is raised for an expected failure: every outcome is a terminal
``ExecutionResult``.
"""

from backend.app.execution_engine.context import (
    CancelToken,
    ExecutionContext,
    ResolvedRequirement,
    RunnerArtifact,
    RunnerOutcome,
)
from backend.app.execution_engine.dataset_gate import GateDecision, evaluate
from backend.app.execution_engine.errors import (
    DatasetGateRejectedError,
    DatasetNotRegisteredError,
    DatasetResolutionError,
    ExecutionCancelledError,
    ExecutionEngineError,
    ExecutionErrorCode,
    ExecutionTimeoutError,
    RequirementError,
    RunnerError,
    RunnerExecutionError,
    RunnerNotFoundError,
    RunnerPreparationError,
    RunnerProtocolError,
    SpecificationError,
    SpecificationNotValidatedError,
    WorkspaceContainmentError,
    WorkspaceError,
    WorkspaceExistsError,
    WorkspaceIdError,
)
from backend.app.execution_engine.lifecycle import (
    ExecutionLifecycle,
    InvalidTransitionError,
    allowed_transitions,
    can_transition,
    is_terminal,
)
from backend.app.execution_engine.observability import (
    RwmTimer,
    collect_environment_metadata,
)
from backend.app.execution_engine.orchestration import ExperimentExecutor
from backend.app.execution_engine.records import (
    ExecutionRecordStore,
    RecordStoreFullError,
    write_result_snapshot,
)
from backend.app.execution_engine.requirements import (
    ALLOWED_REQUIREMENT_KEYS,
    DatasetRequirement,
    parse_requirement,
    parse_requirements,
)
from backend.app.execution_engine.runners import (
    DEFAULT_RUNNER_ID,
    DeterministicMockRunner,
    ExecutionRunner,
    available_runners,
    get_runner,
)
from backend.app.execution_engine.settings import ExecutionSettings
from backend.app.execution_engine.vocabulary import (
    DeviationCode,
    ExecutionMode,
    FailureStage,
    RunnerKind,
    RunnerStatus,
)
from backend.app.execution_engine.workspace import CleanupReport, ExecutionWorkspace

__all__ = [
    # orchestration
    "ExperimentExecutor",
    "ExecutionSettings",
    # lifecycle
    "ExecutionLifecycle",
    "InvalidTransitionError",
    "allowed_transitions",
    "can_transition",
    "is_terminal",
    # context
    "CancelToken",
    "ExecutionContext",
    "ResolvedRequirement",
    "RunnerArtifact",
    "RunnerOutcome",
    # gate and requirements
    "GateDecision",
    "evaluate",
    "ALLOWED_REQUIREMENT_KEYS",
    "DatasetRequirement",
    "parse_requirement",
    "parse_requirements",
    # runners
    "DEFAULT_RUNNER_ID",
    "DeterministicMockRunner",
    "ExecutionRunner",
    "available_runners",
    "get_runner",
    # workspace
    "CleanupReport",
    "ExecutionWorkspace",
    # records
    "ExecutionRecordStore",
    "RecordStoreFullError",
    "write_result_snapshot",
    # observability
    "RwmTimer",
    "collect_environment_metadata",
    # vocabulary
    "DeviationCode",
    "ExecutionMode",
    "FailureStage",
    "RunnerKind",
    "RunnerStatus",
    # errors
    "ExecutionEngineError",
    "ExecutionErrorCode",
    "DatasetGateRejectedError",
    "DatasetNotRegisteredError",
    "DatasetResolutionError",
    "ExecutionCancelledError",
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
