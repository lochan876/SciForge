"""Execution orchestration (Phase B).

:class:`ExperimentExecutor` owns one execution from acceptance to a terminal
``ExecutionResult``. It never raises for an expected failure: every outcome is a
populated result.

Ordering (correction R-4)
-------------------------
::

    queued
      -> preparing   workspace created, requirements resolved, dataset gated,
                     context built, runner selected, runner.prepare(context, cancel)
      -> running     ONLY after runner.prepare() succeeded; runtime clock starts
      -> completed | failed | cancelled

A failure in ``preparing`` (including ``runner.prepare``) yields ``failed`` from
``preparing``: the execution never reaches ``running`` and ``runtime_seconds``
stays ``None``.

Outcome mapping (correction C-2) -- total, no extra shared statuses
------------------------------------------------------------------
===============  ==========================================================
runner status     ExecutionResult
===============  ==========================================================
``succeeded``     ``completed``
``failed``        ``failed`` + ``RUNNER_EXECUTION_FAILED`` (or the typed error)
``cancelled``     ``cancelled``, ``error=None``
``timed_out``     ``failed`` + ``EXECUTION_TIMEOUT``
===============  ==========================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from backend.app.dataset_manager import DatasetManager
from backend.app.execution_engine.context import (
    CancelToken,
    ExecutionContext,
    ResolvedRequirement,
    RunnerOutcome,
)
from backend.app.execution_engine.dataset_gate import GateDecision, evaluate
from backend.app.execution_engine.errors import (
    DatasetGateRejectedError,
    ExecutionEngineError,
    ExecutionErrorCode,
    RunnerExecutionError,
    RunnerPreparationError,
    RunnerProtocolError,
    SpecificationNotValidatedError,
)
from backend.app.execution_engine.guard import (
    ARTIFACT_KEYS,
    build_artifact,
    resolve_artifact_path,
    validate_execution_id,
)
from backend.app.execution_engine.lifecycle import ExecutionLifecycle
from backend.app.execution_engine.observability import (
    RwmTimer,
    collect_environment_metadata,
    get_logger,
)
from backend.app.execution_engine.records import (
    ExecutionRecordStore,
    write_result_snapshot,
)
from backend.app.execution_engine.redaction import reason_code
from backend.app.execution_engine.requirements import (
    check_requirement_columns,
    parse_requirements,
    resolve_requirement,
)
from backend.app.execution_engine.runners import DEFAULT_RUNNER_ID, get_runner
from backend.app.execution_engine.settings import ExecutionSettings
from backend.app.execution_engine.vocabulary import (
    DeviationCode,
    ExecutionMode,
    FailureStage,
    RunnerStatus,
)
from backend.app.execution_engine.workspace import CleanupReport, ExecutionWorkspace
from backend.app.schemas.execution import ExecutionResult
from backend.app.schemas.experiment import ExperimentSpec

logger = get_logger()


@dataclass
class _Pipeline:
    """Mutable state threaded through one execution."""

    execution_id: str
    experiment_id: str
    attempt_number: int
    spec_fingerprint: str
    lifecycle: ExecutionLifecycle
    workspace: ExecutionWorkspace | None = None
    context: ExecutionContext | None = None
    datasets: list[ResolvedRequirement] = field(default_factory=list)
    deviations: list[str] = field(default_factory=list)
    gates: list[GateDecision] = field(default_factory=list)
    timer: RwmTimer = field(default_factory=RwmTimer)
    runner_id: str = DEFAULT_RUNNER_ID
    reached_running: bool = False
    artifacts: list[dict[str, object]] = field(default_factory=list)
    metrics: dict[str, object] | None = None
    resource_usage: dict[str, object] | None = None
    cleanup: CleanupReport | None = None
    cancel: CancelToken = field(default_factory=CancelToken)


def _spec_fingerprint(spec: ExperimentSpec) -> str:
    """Stable digest of the specification's canonical JSON form."""

    import hashlib
    import json

    payload = json.dumps(spec.model_dump(mode="json"), sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ExperimentExecutor:
    """Coordinates one experiment execution against a runner."""

    def __init__(
        self,
        dataset_manager: DatasetManager,
        settings: ExecutionSettings | None = None,
        records: ExecutionRecordStore | None = None,
    ) -> None:
        self._datasets = dataset_manager
        self._settings = settings or ExecutionSettings()
        self._records = records or ExecutionRecordStore(self._settings.record_capacity)

    @property
    def settings(self) -> ExecutionSettings:
        return self._settings

    @property
    def records(self) -> ExecutionRecordStore:
        return self._records

    # -- public API ---------------------------------------------------------

    def execute(
        self,
        spec: ExperimentSpec,
        *,
        execution_id: str,
        runner_id: str | None = None,
        runner_options: dict[str, object] | None = None,
        attempt_number: int = 1,
        cancel_token: CancelToken | None = None,
    ) -> ExecutionResult:
        """Run one execution and return a terminal ``ExecutionResult``.

        Never raises for an expected failure: failures are reported in the
        returned result. A programming error inside the engine is converted to a
        ``failed`` result with ``EXECUTION_INTERNAL_ERROR``.
        """

        resolved_runner_id = runner_id or DEFAULT_RUNNER_ID
        pipeline = _Pipeline(
            execution_id=execution_id,
            experiment_id=getattr(spec, "experiment_id", ""),
            attempt_number=attempt_number,
            spec_fingerprint=_safe_fingerprint(spec),
            lifecycle=ExecutionLifecycle(execution_id, state="queued"),
            runner_id=resolved_runner_id,
        )

        pipeline.cancel = cancel_token or CancelToken()
        try:
            return self._run_pipeline(pipeline, spec, runner_options or {})
        except ExecutionEngineError as exc:
            return self._finish_failed(pipeline, exc)
        except Exception as exc:  # noqa: BLE001 - last-resort guard
            logger.exception("unexpected execution failure")
            # Correction B-2: the message and any traceback stay in the log.
            # Only a bounded reason code reaches result metadata.
            internal = ExecutionEngineError(
                "Unexpected execution failure.",
                details={"reason": reason_code(exc)},
                stage=FailureStage.FINALISATION.value,
            )
            internal.error_code = ExecutionErrorCode.EXECUTION_INTERNAL_ERROR
            return self._finish_failed(pipeline, internal)

    # -- pipeline -----------------------------------------------------------

    def _run_pipeline(
        self,
        pipeline: _Pipeline,
        spec: ExperimentSpec,
        runner_options: dict[str, object],
    ) -> ExecutionResult:
        # ---- queued -> preparing ------------------------------------------
        validate_execution_id(pipeline.execution_id)
        self._validate_spec(spec)

        if pipeline.cancel.is_cancelled():
            # Cancelled before any workspace exists (correction R-8).
            pipeline.lifecycle.cancel()
            return self._finish_cancelled(pipeline, before_running=True)

        pipeline.lifecycle.transition("preparing")
        logger.info("execution %s: preparing", pipeline.execution_id)

        # 1. workspace (atomic, never reused)
        pipeline.workspace = ExecutionWorkspace.create(
            pipeline.execution_id, self._settings
        )

        # 2. requirements + dataset gate
        self._resolve_datasets(pipeline, spec)

        # 3. execution context (frozen snapshot)
        pipeline.context = self._build_context(pipeline, spec)
        self._write_manifest(pipeline)

        # 4. runner preparation -- still inside `preparing` (R-4)
        runner = get_runner(pipeline.runner_id, **runner_options)
        cancel = pipeline.cancel
        try:
            runner.prepare(pipeline.context, cancel)
        except Exception as exc:  # noqa: BLE001 - any failure blocks `running`
            raise RunnerPreparationError(
                "Runner preparation failed.",
                details={
                    "runner_id": pipeline.runner_id,
                    "reason": reason_code(exc),
                },
                stage=FailureStage.RUNNER_PREPARATION.value,
            ) from exc

        if cancel.is_cancelled():
            # Cooperative preparation cancellation (C-1): never reaches `running`.
            pipeline.lifecycle.cancel()
            return self._finish_cancelled(pipeline, before_running=True)

        # ---- preparing -> running -----------------------------------------
        pipeline.lifecycle.transition("running")
        pipeline.reached_running = True
        pipeline.timer.start()  # timeout clock begins here (R-5)
        logger.info("execution %s: running", pipeline.execution_id)

        outcome: RunnerOutcome
        try:
            outcome = runner.run(pipeline.context, cancel)
            self._validate_outcome(outcome)
        except ExecutionEngineError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RunnerExecutionError(
                "Runner raised during execution.",
                details={
                    "runner_id": pipeline.runner_id,
                    "reason": reason_code(exc),
                },
                stage=FailureStage.RUNNING.value,
            ) from exc
        finally:
            pipeline.timer.stop()  # runtime measured by the orchestrator only

        try:
            runner.terminate(pipeline.context)
        except Exception:  # noqa: BLE001 - terminate must never break the result
            logger.warning("runner terminate() raised; continuing", exc_info=True)

        return self._apply_outcome(pipeline, outcome)

    # -- stages -------------------------------------------------------------

    @staticmethod
    def _validate_spec(spec: ExperimentSpec) -> None:
        if not isinstance(spec, ExperimentSpec):
            raise ExecutionEngineError(
                "execute() requires an ExperimentSpec instance.",
                details={"type": type(spec).__name__},
                stage=FailureStage.VALIDATION.value,
            )
        if spec.validation_status != "validated":
            raise SpecificationNotValidatedError(
                "The experiment specification is not validated; refusing to execute.",
                details={"validation_status": spec.validation_status},
                stage=FailureStage.VALIDATION.value,
            )

    def _resolve_datasets(self, pipeline: _Pipeline, spec: ExperimentSpec) -> None:
        """Resolve every requirement, gate it, and collect deviations."""

        requirements = parse_requirements(spec.dataset_requirements)

        for requirement in requirements:
            definition, inspection = resolve_requirement(
                requirement, self._datasets, mode="full"
            )

            present = {column.name for column in getattr(inspection, "columns", [])}
            definition_features = list(getattr(definition, "feature_columns", []))
            definition_targets = list(getattr(definition, "target_columns", []))

            deviations = check_requirement_columns(
                requirement,
                present_columns=present,
                definition_features=definition_features,
                definition_targets=definition_targets,
            )

            gate = evaluate(
                dataset_id=requirement.dataset_id,
                issues=list(getattr(inspection, "issues", [])),
                feature_columns=definition_features,
                target_columns=definition_targets,
            )
            pipeline.gates.append(gate)
            pipeline.deviations.extend(gate.deviations)
            pipeline.deviations.extend(deviations)

            if not gate.gate_passed:
                raise DatasetGateRejectedError(
                    f"Dataset '{requirement.dataset_id}' failed inspection with "
                    f"{len(gate.blocking_issues)} error-level issue(s).",
                    details={
                        "dataset_id": requirement.dataset_id,
                        "blocking_issues": [
                            {
                                "code": issue.code.value,
                                "message": issue.message,
                                "field": issue.field,
                                "column": issue.column,
                            }
                            for issue in gate.blocking_issues
                        ],
                    },
                    stage=FailureStage.PREPARATION.value,
                )

            # Constraints are recorded, never enforced in Phase B.
            for name in requirement.constraints:
                pipeline.deviations.append(
                    f"{DeviationCode.CONSTRAINT_NOT_ENFORCED.value}:{name}"
                )

            metadata = self._datasets.to_metadata(definition, inspection)

            pipeline.datasets.append(
                ResolvedRequirement(
                    dataset_id=requirement.dataset_id,
                    artifact_path=Path(getattr(inspection, "artifact_path")),
                    file_location=getattr(inspection, "file_location"),
                    fingerprint=getattr(inspection, "fingerprint", None),
                    metadata=metadata,
                    gate_passed=gate.gate_passed,
                    roles_resolved=gate.roles_resolved,
                    feature_columns=gate.feature_columns,
                    target_columns=gate.target_columns,
                    deviations=list(gate.deviations),
                    constraints=dict(requirement.constraints),
                )
            )

    def _build_context(
        self, pipeline: _Pipeline, spec: ExperimentSpec
    ) -> ExecutionContext:
        workspace = pipeline.workspace
        assert workspace is not None  # narrowed for type checkers
        return ExecutionContext(
            execution_id=pipeline.execution_id,
            experiment_id=pipeline.experiment_id,
            attempt_number=pipeline.attempt_number,
            spec_fingerprint=pipeline.spec_fingerprint,
            workspace_root=workspace.root,
            inputs_dir=workspace.inputs_dir,
            outputs_dir=workspace.outputs_dir,
            logs_dir=workspace.logs_dir,
            tmp_dir=workspace.tmp_dir,
            datasets=list(pipeline.datasets),
            deviations=list(pipeline.deviations),
            random_seed=spec.random_seed,
            runtime_timeout_seconds=self._settings.runtime_timeout_seconds,
            runner_configuration={
                "runner_id": pipeline.runner_id,
                "execution_mode": ExecutionMode.MOCK.value,
            },
        )

    def _write_manifest(self, pipeline: _Pipeline) -> None:
        """Write the immutable per-execution manifest."""

        import json

        workspace = pipeline.workspace
        assert workspace is not None and pipeline.context is not None
        manifest = {
            "execution_id": pipeline.execution_id,
            "experiment_id": pipeline.experiment_id,
            "attempt_number": pipeline.attempt_number,
            "spec_fingerprint": pipeline.spec_fingerprint,
            "execution_mode": ExecutionMode.MOCK.value,
            "runner_id": pipeline.runner_id,
            "runtime_timeout_seconds": self._settings.runtime_timeout_seconds,
            "datasets": [
                {
                    "dataset_id": dataset.dataset_id,
                    "file_location": dataset.file_location,
                    "fingerprint": dataset.fingerprint,
                    "roles_resolved": dataset.roles_resolved,
                    "target_columns": dataset.target_columns,
                }
                for dataset in pipeline.datasets
            ],
            "deviations": list(pipeline.deviations),
        }
        workspace.manifest_path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
        )

    @staticmethod
    def _validate_outcome(outcome: RunnerOutcome) -> None:
        """Reject anything outside the four permitted runner statuses (C-2)."""

        allowed = {status.value for status in RunnerStatus}
        if outcome.status not in allowed:
            raise RunnerProtocolError(
                f"Runner reported an unknown status {outcome.status!r}; "
                f"permitted: {sorted(allowed)}.",
                details={"status": outcome.status},
                stage=FailureStage.RUNNING.value,
            )
        for artifact in outcome.artifacts:
            if set(artifact.as_dict()) != ARTIFACT_KEYS:  # pragma: no cover - enforced by type
                raise RunnerProtocolError(
                    "Runner emitted an artifact with a non-frozen key set.",
                    details={"keys": sorted(artifact.as_dict())},
                    stage=FailureStage.RUNNING.value,
                )

    def _apply_outcome(
        self, pipeline: _Pipeline, outcome: RunnerOutcome
    ) -> ExecutionResult:
        """Map a runner outcome onto the shared execution result (C-2)."""

        # Artifacts are validated before they are trusted (R-7).
        if outcome.artifacts:
            pipeline.artifacts = self._collect_artifacts(pipeline, outcome)

        if outcome.status == RunnerStatus.SUCCEEDED.value:
            pipeline.lifecycle.transition("completed")
            return self._finish_completed(pipeline, outcome)

        if outcome.status == RunnerStatus.CANCELLED.value:
            pipeline.lifecycle.transition("cancelled")
            return self._finish_cancelled(pipeline, before_running=False)

        if outcome.status == RunnerStatus.TIMED_OUT.value:
            raise _TimeoutSignal(
                "Execution exceeded its runtime budget.",
                details={"timeout_seconds": self._settings.runtime_timeout_seconds},
                stage=FailureStage.RUNNING.value,
            )

        # failed
        raise RunnerExecutionError(
            outcome.error_message or "Runner reported failure.",
            details=dict(outcome.error_details or {}),
            stage=FailureStage.RUNNING.value,
        )

    def _collect_artifacts(
        self, pipeline: _Pipeline, outcome: RunnerOutcome
    ) -> list[dict[str, object]]:
        """Validate and describe every artifact the runner declared."""

        workspace = pipeline.workspace
        assert workspace is not None
        collected: list[dict[str, object]] = []
        for artifact in outcome.artifacts:
            resolved = resolve_artifact_path(
                artifact.relative_path,
                workspace_root=workspace.root,
                outputs_dir=workspace.outputs_dir,
            )
            collected.append(
                build_artifact(
                    artifact.name,
                    resolved,
                    workspace_root=workspace.root,
                    media_type=artifact.media_type,
                )
            )
        return collected

    # -- terminal states ----------------------------------------------------

    def _finish_completed(
        self, pipeline: _Pipeline, outcome: RunnerOutcome
    ) -> ExecutionResult:
        pipeline.metrics = outcome.metrics
        pipeline.resource_usage = outcome.resource_usage
        return self._finalise(pipeline, error=None)

    def _finish_cancelled(
        self, pipeline: _Pipeline, *, before_running: bool
    ) -> ExecutionResult:
        logger.info("execution %s: cancelled", pipeline.execution_id)
        return self._finalise(
            pipeline,
            error=None,
            cleanup_outcome=(
                "cancelled_before_running" if before_running else "cancelled"
            ),
        )

    def _finish_failed(
        self, pipeline: _Pipeline, exc: ExecutionEngineError
    ) -> ExecutionResult:
        """Convert an engine exception into a terminal ``failed`` result."""

        if pipeline.lifecycle.state not in {"completed", "failed", "cancelled"}:
            pipeline.lifecycle.fail()

        logger.warning(
            "execution %s failed: %s (%s)",
            pipeline.execution_id,
            exc.error_code.value,
            exc.message,
        )
        stage = exc.stage
        cleanup_outcome = (
            "preparation_failed"
            if stage in {
                FailureStage.VALIDATION.value,
                FailureStage.PREPARATION.value,
                FailureStage.RUNNER_PREPARATION.value,
            }
            else "failed"
        )
        return self._finalise(
            pipeline,
            error=exc.to_api_error(execution_id=pipeline.execution_id),
            cleanup_outcome=cleanup_outcome,
        )

    def _finalise(
        self,
        pipeline: _Pipeline,
        *,
        error,
        cleanup_outcome: str | None = None,
    ) -> ExecutionResult:
        """Build the result, apply cleanup, persist, and store.

        Cleanup and snapshot failures are recorded as deviations and never change
        the primary outcome (correction C-3 and R-9).
        """

        if cleanup_outcome is None:
            cleanup_outcome = "completed" if error is None else "failed"

        if pipeline.workspace is not None:
            pipeline.cleanup = pipeline.workspace.cleanup(cleanup_outcome)
            deviation = pipeline.cleanup.deviation()
            if deviation:
                pipeline.deviations.append(deviation)
                logger.warning("workspace cleanup failed: %s", pipeline.cleanup.failure)

        runtime = pipeline.timer.elapsed if pipeline.reached_running else None
        logs_reference = "logs/execution.log"
        if pipeline.workspace is not None:
            logs_reference = pipeline.workspace.logs_reference()

        result = ExecutionResult(
            execution_id=pipeline.execution_id,
            experiment_id=pipeline.experiment_id,
            attempt_number=pipeline.attempt_number,
            status=pipeline.lifecycle.state,
            started_at=pipeline.lifecycle.started_at,
            completed_at=pipeline.lifecycle.completed_at,
            dataset_metadata=[dataset.metadata for dataset in pipeline.datasets],
            implementation_details={
                "runner_id": pipeline.runner_id,
                "execution_mode": ExecutionMode.MOCK.value,
                "mock": {
                    "training_performed": False,
                    "dataset_readiness_assessed": False,
                    "synthetic_metrics": pipeline.metrics is not None,
                },
            },
            environment=collect_environment_metadata(runner_id=pipeline.runner_id),
            execution_configuration={
                "execution_mode": ExecutionMode.MOCK.value,
                "runner_id": pipeline.runner_id,
                "runtime_timeout_seconds": self._settings.runtime_timeout_seconds,
                "spec_fingerprint": pipeline.spec_fingerprint,
            },
            metrics=pipeline.metrics,
            runtime_seconds=runtime,
            resource_usage=pipeline.resource_usage,
            artifacts=list(pipeline.artifacts),
            logs_reference=logs_reference if pipeline.workspace is not None else None,
            deviations=list(pipeline.deviations),
            error=error,
        )

        pipeline.lifecycle.assert_consistent(has_error=error is not None)

        # Best-effort snapshot: never alters the primary outcome.
        if pipeline.workspace is not None and cleanup_outcome not in {
            "preparation_failed",
            "cancelled_before_running",
        }:
            failure = write_result_snapshot(result, pipeline.workspace.snapshot_path)
            if failure:
                pipeline.deviations.append(
                    f"{DeviationCode.SNAPSHOT_WRITE_FAILED.value}:{failure}"
                )
                result = result.model_copy(update={"deviations": list(pipeline.deviations)})
                logger.warning("result snapshot failed: %s", failure)

        self._records.put(pipeline.execution_id, result)
        return result


class _TimeoutSignal(ExecutionEngineError):
    """Internal signal: the runner reported ``timed_out``."""

    error_code = ExecutionErrorCode.EXECUTION_TIMEOUT


def _safe_fingerprint(spec: object) -> str:
    try:
        return _spec_fingerprint(spec)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001 - never fail because of fingerprinting
        return "sha256:unavailable"


__all__ = ["ExperimentExecutor"]
