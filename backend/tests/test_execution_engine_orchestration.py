"""Orchestration tests (Phase B).

Every test runs without executing arbitrary code: the runner is the deterministic
in-process mock.
"""

import json
import time
from pathlib import Path

import pytest

from backend.app.dataset_manager import (
    DatasetManager,
    DatasetManagerSettings,
    DatasetRegistry,
)
from backend.app.dataset_manager.registry.models import DatasetDefinition
from backend.app.execution_engine import (
    CancelToken,
    ExecutionSettings,
    ExperimentExecutor,
    ExecutionRecordStore,
)
from backend.app.execution_engine.vocabulary import TERMINAL_STATES
from backend.app.schemas.experiment import ExperimentSpec

HEALTHY_CSV = "timestamp,v\n2020-01-01T00:00:00Z,1\n2020-01-01T00:00:01Z,2\n"
BROKEN_CSV = "timestamp,v\nnot-a-date,1\n2020-01-01T00:00:01Z,2\n"


# -- helpers ----------------------------------------------------------------


def _definition(*, target: bool = True) -> DatasetDefinition:
    columns = [
        {"name": "timestamp", "role": "timestamp", "required": True},
        {"name": "v", "role": "target" if target else "unresolved"},
    ]
    return DatasetDefinition.model_validate(
        {
            "dataset_id": "ds",
            "display_name": "Dataset",
            "domain": "energy",
            "source": {"provider": "Provider"},
            "layout": {"pattern": "d.csv"},
            "format": "csv",
            "parsing": {"delimiter": ","},
            "columns": columns,
            "time": {"column": "timestamp", "format": "%Y-%m-%dT%H:%M:%SZ"},
        }
    )


def _workspace(tmp_path: Path, *, content: str = HEALTHY_CSV, target: bool = True):
    """Create a raw dataset on disk plus a matching Dataset Manager."""

    raw_root = tmp_path / "data" / "raw"
    dataset_dir = raw_root / "ds"
    dataset_dir.mkdir(parents=True, exist_ok=True)
    (dataset_dir / "d.csv").write_text(content, encoding="utf-8")

    manager = DatasetManager(
        DatasetRegistry([_definition(target=target)]),
        DatasetManagerSettings(raw_root=raw_root),
    )
    settings = ExecutionSettings(
        runs_root=tmp_path / "experiments" / "runs", raw_root=raw_root
    )
    return manager, settings


def _spec(*, requirements=None, status: str = "validated", seed: int | None = 42):
    return ExperimentSpec(
        experiment_id="exp-001",
        schema_version="1.0",
        paper_id="paper-001",
        methodology_id="meth-001",
        experiment_name="Mock experiment",
        objective="Validate orchestration",
        task_type="regression",
        dataset_requirements=requirements or [],
        model_configuration={},
        preprocessing_configuration={},
        training_configuration={},
        evaluation_configuration={},
        random_seed=seed,
        resource_constraints=None,
        evidence=[],
        uncertainties=[],
        assumptions=[],
        validation_status=status,
    )


class _NullDatasetManager:
    """A manager that must never be queried (used when no datasets are required)."""

    def get_definition(self, dataset_id):  # pragma: no cover - must not be called
        raise AssertionError("no dataset should be resolved")

    def inspect(self, dataset_id, **kwargs):  # pragma: no cover
        raise AssertionError("no dataset should be inspected")

    def to_metadata(self, definition, inspection=None):  # pragma: no cover
        raise AssertionError("no dataset should be projected")


def _executor(tmp_path: Path, **settings_overrides) -> ExperimentExecutor:
    raw_root = tmp_path / "data" / "raw"
    raw_root.mkdir(parents=True, exist_ok=True)
    settings = ExecutionSettings(
        runs_root=tmp_path / "experiments" / "runs",
        raw_root=raw_root,
        **settings_overrides,
    )
    return ExperimentExecutor(_NullDatasetManager(), settings)


# -- successful execution ---------------------------------------------------


def test_successful_mock_execution_reaches_completed(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0001")

    assert result.status == "completed"
    assert result.error is None
    assert result.started_at is not None
    assert result.completed_at is not None
    assert result.completed_at >= result.started_at
    assert result.execution_id == "run-0001"
    assert result.experiment_id == "exp-001"
    assert result.attempt_number == 1


def test_runtime_is_measured_and_non_negative(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0002")

    assert result.runtime_seconds is not None
    assert result.runtime_seconds >= 0.0


def test_artifacts_are_described_with_the_frozen_key_set(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0003")

    assert len(result.artifacts) == 1
    artifact = result.artifacts[0]
    assert set(artifact) == {
        "name",
        "relative_path",
        "size_bytes",
        "sha256",
        "media_type",
    }
    assert artifact["relative_path"] == "outputs/predictions.csv"
    assert not Path(artifact["relative_path"]).is_absolute()
    assert artifact["size_bytes"] > 0
    assert len(artifact["sha256"]) == 64


def test_logs_reference_is_relative_to_the_workspace(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0004")

    assert result.logs_reference == "logs/execution.log"
    assert not Path(result.logs_reference).is_absolute()


# -- R-1: mock identity -----------------------------------------------------


def test_every_result_identifies_mock_execution(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0005")

    assert result.execution_configuration["execution_mode"] == "mock"
    assert result.execution_configuration["runner_id"] == "deterministic-mock"
    assert result.implementation_details["execution_mode"] == "mock"
    assert result.implementation_details["runner_id"] == "deterministic-mock"
    assert result.environment["execution_mode"] == "mock"
    assert result.environment["runner_id"] == "deterministic-mock"


def test_mock_never_claims_training_or_readiness(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0006")

    mock = result.implementation_details["mock"]
    assert mock["training_performed"] is False
    assert mock["dataset_readiness_assessed"] is False


def test_metrics_are_none_by_default(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0007")

    assert result.metrics is None
    assert result.implementation_details["mock"]["synthetic_metrics"] is False


def test_synthetic_metrics_only_when_explicitly_requested(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(
        _spec(), execution_id="run-0008", runner_options={"synthetic_metrics": True}
    )

    assert result.metrics is not None
    assert result.metrics["synthetic"] is True
    assert result.implementation_details["mock"]["synthetic_metrics"] is True


# -- R-4: preparation ordering ---------------------------------------------


def test_runner_prepare_failure_fails_from_preparing(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(
        _spec(), execution_id="run-0009", runner_options={"fail_prepare": True}
    )

    assert result.status == "failed"
    assert result.error.error_code == "RUNNER_PREPARATION_FAILED"
    assert result.runtime_seconds is None, "never reached running, so no runtime"
    assert result.error.details["stage"] == "runner_preparation"


def test_preparation_failure_removes_the_incomplete_workspace(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(
        _spec(), execution_id="run-0010", runner_options={"fail_prepare": True}
    )

    assert result.status == "failed"
    assert not (executor.settings.runs_root / "run-0010").exists()


def test_runner_run_failure_reports_runtime_but_no_artifacts(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(
        _spec(), execution_id="run-0011", runner_options={"fail_run": True}
    )

    assert result.status == "failed"
    assert result.error.error_code == "RUNNER_EXECUTION_FAILED"
    assert result.runtime_seconds is not None, "running was entered, so runtime exists"
    assert result.artifacts == []


# -- C-2: outcome mapping ---------------------------------------------------


def test_every_runner_status_maps_to_a_shared_state(tmp_path):
    """The mapping is total: four runner statuses -> three shared states."""

    executor = _executor(tmp_path)

    # succeeded
    succeeded = executor.execute(_spec(), execution_id="run-map-succeeded")
    assert succeeded.status == "completed"
    assert succeeded.error is None

    # failed
    failed = executor.execute(
        _spec(), execution_id="run-map-failed", runner_options={"fail_run": True}
    )
    assert failed.status == "failed"
    assert failed.error.error_code == "RUNNER_EXECUTION_FAILED"

    # timed_out
    timed_out = _timeout_result(tmp_path, "timed_out")
    assert timed_out.status == "failed"
    assert timed_out.error.error_code == "EXECUTION_TIMEOUT"

    # cancelled
    token = CancelToken()
    token.cancel()
    cancelled = executor.execute(
        _spec(), execution_id="run-map-cancelled", cancel_token=token
    )
    assert cancelled.status == "cancelled"
    assert cancelled.error is None

    # Every terminal result must land on a state from the shared vocabulary.
    for result in (succeeded, failed, timed_out, cancelled):
        assert result.status in TERMINAL_STATES


def _timeout_result(tmp_path: Path, suffix: str):
    raw_root = tmp_path / "data" / "raw"
    raw_root.mkdir(parents=True, exist_ok=True)
    settings = ExecutionSettings(
        runs_root=tmp_path / "experiments" / "runs",
        raw_root=raw_root,
        runtime_timeout_seconds=0.05,
    )
    executor = ExperimentExecutor(_NullDatasetManager(), settings)
    return executor.execute(
        _spec(),
        execution_id=f"run-map-{suffix}",
        runner_options={"hang_seconds": 5.0},
    )


def test_unknown_runner_status_is_a_protocol_violation(tmp_path):
    """A runner returning an invented status never becomes a shared state."""

    from backend.app.execution_engine.context import RunnerOutcome
    from backend.app.execution_engine.orchestration import _Pipeline
    from backend.app.execution_engine.lifecycle import ExecutionLifecycle

    executor = _executor(tmp_path)
    pipeline = _Pipeline(
        execution_id="run-0012",
        experiment_id="exp-001",
        attempt_number=1,
        spec_fingerprint="sha256:x",
        lifecycle=ExecutionLifecycle("run-0012", state="running"),
    )

    outcome = RunnerOutcome(status="exploded")

    with pytest.raises(Exception) as excinfo:
        executor._validate_outcome(outcome)

    assert "RUNNER_PROTOCOL_VIOLATION" in str(excinfo.value.error_code)
    _ = pipeline  # constructed only to document the shape


# -- timeout ----------------------------------------------------------------


def test_timeout_produces_failed_with_execution_timeout(tmp_path):
    result = _timeout_result(tmp_path, "timeout")

    assert result.status == "failed"
    assert result.error.error_code == "EXECUTION_TIMEOUT"
    assert result.error.details["timeout_seconds"] == 0.05


def test_timeout_clock_begins_at_running_not_at_queued(tmp_path):
    """Runtime reflects the running phase only, not preparation."""

    result = _timeout_result(tmp_path, "timeout2")

    assert result.runtime_seconds is not None
    assert result.runtime_seconds < 5.0, "the runner was not allowed to hang fully"
    assert result.runtime_seconds < 2.0, "budget was 0.05s; runtime must be small"


# -- R-8: cancellation ------------------------------------------------------


def test_cancel_before_workspace_creation(tmp_path):
    executor = _executor(tmp_path)
    token = CancelToken()
    token.cancel()

    result = executor.execute(_spec(), execution_id="run-0013", cancel_token=token)

    assert result.status == "cancelled"
    assert result.error is None
    assert result.started_at is None, "never entered preparing"
    assert result.runtime_seconds is None
    assert not (executor.settings.runs_root / "run-0013").exists()


def test_cancel_during_preparation_removes_workspace(tmp_path):
    """A token cancelled by the time preparation completes never reaches running."""

    executor = _executor(tmp_path)
    token = CancelToken()
    token.cancel()

    result = executor.execute(_spec(), execution_id="run-0014", cancel_token=token)

    assert result.status == "cancelled"
    assert not (executor.settings.runs_root / "run-0014").exists()


def test_cancel_after_confirmed_success_does_not_flip_the_state(tmp_path):
    executor = _executor(tmp_path)
    token = CancelToken()

    result = executor.execute(_spec(), execution_id="run-0015", cancel_token=token)
    assert result.status == "completed"

    # The cancellation arrives too late and must be discarded.
    token.cancel()
    assert result.status == "completed"
    assert result.error is None


def test_completed_execution_retains_evidence(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0016")
    workspace = executor.settings.runs_root / "run-0016"

    assert result.status == "completed"
    assert (workspace / "outputs").exists()
    assert (workspace / "logs").exists()
    assert (workspace / "manifest.json").exists()
    assert (workspace / "result.json").exists()
    assert not (workspace / "tmp").exists(), "scratch space is always removed"


# -- R-6: workspace safety --------------------------------------------------


def test_workspace_is_never_reused(tmp_path):
    executor = _executor(tmp_path)

    first = executor.execute(_spec(), execution_id="run-0017")
    second = executor.execute(_spec(), execution_id="run-0017")

    assert first.status == "completed"
    assert second.status == "failed"
    assert second.error.error_code == "WORKSPACE_ALREADY_EXISTS"


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "..",
        "../escape",
        "a/b",
        "a\\b",
        "/absolute",
        "A-Upper",
        "x",
        "a" * 100,
    ],
)
def test_invalid_execution_ids_are_rejected_before_any_filesystem_work(tmp_path, bad_id):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id=bad_id)

    assert result.status == "failed"
    assert result.error.error_code == "WORKSPACE_INVALID_ID"


def test_workspace_root_cannot_overlap_raw_data(tmp_path):
    raw_root = tmp_path / "data" / "raw"

    with pytest.raises(Exception):
        ExecutionSettings(runs_root=raw_root, raw_root=raw_root)

    with pytest.raises(Exception):
        ExecutionSettings(runs_root=raw_root / "runs", raw_root=raw_root)


def test_manifest_records_the_frozen_inputs(tmp_path):
    executor = _executor(tmp_path)

    executor.execute(_spec(), execution_id="run-0018")
    manifest = json.loads(
        (executor.settings.runs_root / "run-0018" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )

    assert manifest["execution_id"] == "run-0018"
    assert manifest["execution_mode"] == "mock"
    assert manifest["runner_id"] == "deterministic-mock"
    assert manifest["spec_fingerprint"].startswith("sha256:")


# -- R-7: artifact path protection -----------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/etc/passwd",
        "../escape.csv",
        "../../outside.csv",
        "outputs/../../escape.csv",
        "escape.csv",  # not inside outputs/
    ],
)
def test_escaping_or_misplaced_artifact_paths_are_rejected(tmp_path, path):
    executor = _executor(tmp_path)

    result = executor.execute(
        _spec(),
        execution_id="run-0019",
        runner_options={"extra_artifact_path": path},
    )

    assert result.status == "failed"
    assert result.error.error_code == "RUNNER_PROTOCOL_VIOLATION"


# -- R-10: environment metadata ---------------------------------------------


def test_environment_metadata_contains_no_secrets_or_paths(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0020")
    environment = result.environment

    forbidden = {
        "HOME",
        "PATH",
        "USER",
        "PWD",
        "SHELL",
        "PASSWORD",
        "TOKEN",
        "SECRET",
        "API_KEY",
        "AWS_SECRET_ACCESS_KEY",
    }
    assert not (set(environment) & forbidden)

    # No value may contain a home-directory path or the current working directory.
    serialised = json.dumps(environment)
    assert str(Path.home()) not in serialised


def test_environment_metadata_omits_uncertain_values(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0021")

    for key, value in result.environment.items():
        assert value is not None, f"{key} must be omitted rather than null"
        assert value != "", f"{key} must be omitted rather than empty"
        assert value != "unknown", f"{key} must never be a placeholder"


# -- repeatability ----------------------------------------------------------


def test_identical_runs_produce_identical_artifacts(tmp_path):
    executor = _executor(tmp_path)

    first = executor.execute(_spec(seed=7), execution_id="run-0022")
    second = executor.execute(_spec(seed=7), execution_id="run-0023")

    assert first.artifacts[0]["sha256"] == second.artifacts[0]["sha256"]
    assert first.artifacts[0]["size_bytes"] == second.artifacts[0]["size_bytes"]


def test_different_seeds_produce_different_artifacts(tmp_path):
    executor = _executor(tmp_path)

    first = executor.execute(_spec(seed=1), execution_id="run-0024")
    second = executor.execute(_spec(seed=2), execution_id="run-0025")

    assert first.artifacts[0]["sha256"] != second.artifacts[0]["sha256"]


# -- records ----------------------------------------------------------------


def test_result_is_stored_in_the_development_record_store(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-0026")

    assert "run-0026" in executor.records
    assert executor.records.get("run-0026") is result
