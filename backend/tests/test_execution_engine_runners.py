"""Runner protocol, mock runner and observability tests (Phase B)."""

import json
from pathlib import Path

import pytest

from backend.app.execution_engine import (
    CancelToken,
    DeterministicMockRunner,
    ExecutionRunner,
    RunnerOutcome,
    RunnerStatus,
    available_runners,
    get_runner,
)
from backend.app.execution_engine.context import ExecutionContext
from backend.app.execution_engine.errors import RunnerNotFoundError
from backend.app.execution_engine.observability import (
    RwmTimer,
    collect_environment_metadata,
    measured,
)
from backend.app.schemas.dataset import DatasetMetadata


def _context(tmp_path: Path, *, timeout: float = 300.0) -> ExecutionContext:
    workspace = tmp_path / "ws"
    for name in ("inputs", "outputs", "logs", "tmp"):
        (workspace / name).mkdir(parents=True, exist_ok=True)
    return ExecutionContext(
        execution_id="run-001",
        experiment_id="exp-001",
        attempt_number=1,
        spec_fingerprint="sha256:abc",
        workspace_root=workspace,
        inputs_dir=workspace / "inputs",
        outputs_dir=workspace / "outputs",
        logs_dir=workspace / "logs",
        tmp_dir=workspace / "tmp",
        runtime_timeout_seconds=timeout,
        random_seed=3,
    )


# -- protocol ---------------------------------------------------------------


def test_only_the_deterministic_mock_runner_is_available():
    """No subprocess or sandbox runner may exist in Phase B."""

    assert available_runners() == ("deterministic-mock",)


def test_mock_runner_satisfies_the_protocol():
    runner = DeterministicMockRunner()

    assert isinstance(runner, ExecutionRunner)
    assert runner.runner_id == "deterministic-mock"


def test_get_runner_returns_the_mock_by_default():
    assert isinstance(get_runner(), DeterministicMockRunner)
    assert get_runner("deterministic-mock").runner_id == "deterministic-mock"


def test_unknown_runner_id_is_rejected():
    with pytest.raises(RunnerNotFoundError) as excinfo:
        get_runner("subprocess")

    assert "subprocess" in str(excinfo.value.details["runner_id"])


def test_runner_outcome_has_no_duration_field():
    """Runtime is owned by the orchestrator (correction R-5)."""

    fields = set(RunnerOutcome.__dataclass_fields__)

    assert "runtime_seconds" not in fields
    assert "duration" not in fields
    assert fields == {
        "status",
        "artifacts",
        "metrics",
        "resource_usage",
        "error_message",
        "error_details",
    }


def test_the_four_permitted_runner_statuses():
    assert {status.value for status in RunnerStatus} == {
        "succeeded",
        "failed",
        "cancelled",
        "timed_out",
    }


# -- C-1: preparation cancellation -----------------------------------------


def test_prepare_accepts_a_cancel_token(tmp_path):
    """The protocol signature is prepare(context, cancel)."""

    runner = DeterministicMockRunner()
    context = _context(tmp_path)
    token = CancelToken()

    runner.prepare(context, token)

    assert runner.prepared is True


def test_prepare_observes_an_already_cancelled_token(tmp_path):
    runner = DeterministicMockRunner()
    context = _context(tmp_path)
    token = CancelToken()
    token.cancel()

    runner.prepare(context, token)

    assert runner.prepare_cancelled is True
    assert runner.prepared is False


def test_run_observes_cancellation_and_reports_cancelled(tmp_path):
    runner = DeterministicMockRunner(hang_seconds=1.0)
    context = _context(tmp_path)
    token = CancelToken()
    token.cancel()

    outcome = runner.run(context, token)

    assert outcome.status == "cancelled"
    assert outcome.error_message is None, "cancellation is not a failure"


def test_run_honours_the_runtime_budget_and_reports_timed_out(tmp_path):
    runner = DeterministicMockRunner(hang_seconds=5.0)
    context = _context(tmp_path, timeout=0.05)

    outcome = runner.run(context, CancelToken())

    assert outcome.status == "timed_out"


def test_run_succeeds_within_budget(tmp_path):
    runner = DeterministicMockRunner(hang_seconds=0.0)
    context = _context(tmp_path, timeout=5.0)

    outcome = runner.run(context, CancelToken())

    assert outcome.status == "succeeded"
    assert outcome.metrics is None, "metrics stay None unless explicitly requested"
    assert len(outcome.artifacts) == 1


def test_terminate_never_raises(tmp_path):
    runner = DeterministicMockRunner()
    context = _context(tmp_path)

    runner.terminate(context)

    assert runner.terminated is True


# -- R-1: mock reporting ----------------------------------------------------


def test_mock_reports_no_training(tmp_path):
    runner = DeterministicMockRunner()
    context = _context(tmp_path)

    outcome = runner.run(context, CancelToken())

    assert outcome.resource_usage["training_performed"] is False
    assert outcome.resource_usage["runner_id"] == "deterministic-mock"


def test_mock_artifact_is_deterministic(tmp_path):
    context = _context(tmp_path)

    first = DeterministicMockRunner().run(context, CancelToken())
    second = DeterministicMockRunner().run(context, CancelToken())

    assert first.artifacts[0].sha256 == second.artifacts[0].sha256


def test_mock_artifact_path_is_relative(tmp_path):
    context = _context(tmp_path)

    outcome = DeterministicMockRunner().run(context, CancelToken())

    assert outcome.artifacts[0].relative_path == "outputs/predictions.csv"
    assert not Path(outcome.artifacts[0].relative_path).is_absolute()


# -- R-5 / observability: runtime measurement -------------------------------


def test_timer_returns_none_when_never_started():
    timer = RwmTimer()

    assert timer.started is False
    assert timer.elapsed is None


def test_timer_measures_a_real_interval():
    import time

    timer = RwmTimer()
    timer.start()
    time.sleep(0.01)
    timer.stop()

    assert timer.elapsed is not None
    assert timer.elapsed >= 0.01


def test_timer_start_is_idempotent():
    timer = RwmTimer()
    timer.start()
    first = timer._started_at
    timer.start()

    assert timer._started_at == first


def test_measured_context_manager_stops_on_exception():
    timer = RwmTimer()

    with pytest.raises(RuntimeError):
        with measured(timer):
            raise RuntimeError("boom")

    assert timer._stopped_at is not None


# -- R-10: environment metadata --------------------------------------------


def test_environment_metadata_is_a_small_allowlist():
    payload = collect_environment_metadata(runner_id="deterministic-mock")

    allowed = {
        "execution_mode",
        "engine_version",
        "runner_id",
        "python_version",
        "python_implementation",
        "platform_system",
        "platform_machine",
        "platform_release",
        "byteorder",
        "clock",
    }
    assert set(payload) <= allowed
    assert payload["execution_mode"] == "mock"
    assert payload["clock"] == "time.monotonic"


def test_environment_metadata_never_contains_os_environ_entries():
    import os

    payload = collect_environment_metadata()
    serialised = json.dumps(payload)

    for key in os.environ:
        # An environment *variable value* must never appear in the payload.
        value = os.environ[key]
        if len(value) >= 8:  # avoid trivially short strings
            assert value not in serialised, f"leaked environment variable {key}"


def test_environment_metadata_has_no_none_or_placeholder_values():
    payload = collect_environment_metadata()

    assert all(value is not None for value in payload.values())
    assert all(value != "unknown" for value in payload.values())
