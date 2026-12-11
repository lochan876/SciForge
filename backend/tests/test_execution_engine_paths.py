"""No absolute path may reach result metadata or the persisted snapshot (B-2/T-3).

The audit reproduced two ways an absolute filesystem path escaped into
``ExecutionResult``:

* ``workspace.py`` built the cleanup deviation from ``str(OSError)``, and
  ``OSError`` renders the absolute path it failed on.
* ``workspace.py`` / ``guard.py`` put absolute paths in ``APIError.details``, and
  ``orchestration.py`` interpolated ``str(exc)`` into failure messages.

These tests drive each route with a real absolute path, then assert on the
**serialised result and the ``result.json`` on disk** — not merely on a deviation
prefix. Both POSIX-style and Windows-style absolute paths are screened for.

The tests never execute arbitrary code: the runner is the in-process mock.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend.app.execution_engine import (
    ExecutionSettings,
    ExecutionWorkspace,
    ExperimentExecutor,
)
from backend.app.execution_engine.redaction import GENERIC_REASON, reason_code
from backend.app.execution_engine.runners import mock as mock_module
from backend.tests.test_execution_engine_orchestration import _executor, _spec

#: A drive-letter path (``C:\...``) or a UNC path (``\\server\share``).
WINDOWS_ABSOLUTE = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\)[^\s\"']*")
#: A POSIX absolute path with at least one segment (``/tmp/...``).
POSIX_ABSOLUTE = re.compile(r"(?<![\w.:/])/[A-Za-z0-9._-]+/[^\s\"']*")


def _serialised(result) -> str:
    """The complete JSON payload a downstream consumer would see."""

    return json.dumps(result.model_dump(mode="json"), default=str)


def _assert_no_paths(text: str, *, context: str, tmp_path: Path) -> None:
    """Fail if ``text`` contains any absolute path, and name what leaked."""

    # The concrete sandbox prefix is the strongest signal.
    assert str(tmp_path) not in text, f"absolute workspace path leaked into {context}"

    for label, pattern in (
        ("POSIX", POSIX_ABSOLUTE),
        ("Windows", WINDOWS_ABSOLUTE),
    ):
        matches = pattern.findall(text)
        if matches:
            raise AssertionError(
                f"{label} absolute path leaked into {context}: {matches[:3]}"
            )


# -- the redaction vocabulary itself ----------------------------------------


@pytest.mark.parametrize(
    "exc,expected",
    [
        (NotADirectoryError(20, "nope", "/tmp/x/y"), "not_a_directory"),
        (IsADirectoryError(21, "isdir", "/tmp/x/y"), "is_a_directory"),
        (PermissionError(13, "denied", "/home/user/secret"), "permission_denied"),
        (FileNotFoundError(2, "gone", "/tmp/x/y"), "not_found"),
        (FileExistsError(17, "exists", "/tmp/x/y"), "already_exists"),
        (OSError(5, "io", "/tmp/x/y"), "os_error"),
        (TimeoutError("slow"), "timeout"),
        (ValueError("/tmp/leaky"), "invalid_value"),
        (TypeError("/tmp/leaky"), "invalid_type"),
        (KeyError("/tmp/leaky"), "missing_key"),
        (AttributeError("/tmp/leaky"), "missing_attribute"),
    ],
)
def test_reason_code_is_bounded_and_path_free(exc, expected):
    code = reason_code(exc)

    assert code == expected
    assert str(exc) not in code
    assert "/" not in code and "\\" not in code
    assert len(code) <= 32


def test_reason_code_collapses_unknown_exceptions():
    class BespokeError(Exception):
        pass

    assert reason_code(BespokeError("/tmp/secret")) == GENERIC_REASON
    assert reason_code(None) == GENERIC_REASON
    assert "/" not in GENERIC_REASON


# -- cleanup deviation -------------------------------------------------------


def _break_tmp(workspace: ExecutionWorkspace) -> None:
    """Replace ``tmp/`` with a regular file so ``shutil.rmtree`` raises OSError."""

    import shutil

    shutil.rmtree(workspace.tmp_dir, ignore_errors=True)
    workspace.tmp_dir.write_text("blocker", encoding="utf-8")


def test_cleanup_failure_deviation_carries_no_absolute_path(tmp_path):
    workspace = ExecutionWorkspace.create("run-t3a", _settings(tmp_path))
    _break_tmp(workspace)

    report = workspace.cleanup("failed")
    deviation = report.deviation()

    assert report.ok is False
    assert deviation is not None
    assert deviation.startswith("cleanup:failed:")
    # The reason is a bounded code, not exception text.
    reason = deviation.split(":", 2)[2]
    assert reason == "not_a_directory"
    assert str(tmp_path) not in deviation
    _assert_no_paths(deviation, context="cleanup deviation", tmp_path=tmp_path)
    # The primary outcome is untouched: the workspace still holds its evidence.
    assert workspace.root.exists()


def test_cleanup_failure_deviation_never_contains_windows_paths(tmp_path, monkeypatch):
    """A Windows-shaped OSError must not smuggle a drive path into the deviation."""

    workspace = ExecutionWorkspace.create("run-t3b", _settings(tmp_path))

    def _raise(self):
        raise PermissionError(13, "denied", r"C:\Users\someone\experiments\runs\x")

    monkeypatch.setattr(ExecutionWorkspace, "_remove_tmp", _raise)

    report = workspace.cleanup("completed")
    deviation = report.deviation()

    assert report.failure == "permission_denied"
    assert deviation == "cleanup:failed:permission_denied"
    assert "C:\\" not in deviation
    _assert_no_paths(deviation, context="cleanup deviation", tmp_path=tmp_path)


def test_cleanup_failure_preserves_the_primary_outcome_end_to_end(tmp_path):
    """A cleanup failure must not change status, error or runtime of a success."""

    class SabotageRunner(mock_module.DeterministicMockRunner):
        """Completes normally, then leaves ``tmp/`` undeletable."""

        def run(self, context, cancel):
            outcome = super().run(context, cancel)
            tmp = Path(context.workspace_root) / "tmp"
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)
            tmp.write_text("blocker", encoding="utf-8")
            return outcome

    executor = _executor(tmp_path)
    from backend.app.execution_engine import runners as runners_pkg

    runners_pkg._RUNNER_FACTORIES["deterministic-mock"] = SabotageRunner
    try:
        result = executor.execute(_spec(), execution_id="run-t3c")
    finally:
        runners_pkg._RUNNER_FACTORIES["deterministic-mock"] = (
            mock_module.DeterministicMockRunner
        )

    # The primary outcome survives the cleanup failure.
    assert result.status == "completed"
    assert result.error is None
    assert result.runtime_seconds is not None

    # The deviation is recorded, and it is path-free.
    cleanup_deviations = [
        item for item in result.deviations if item.startswith("cleanup:failed:")
    ]
    assert len(cleanup_deviations) == 1
    _assert_no_paths(
        cleanup_deviations[0], context="result deviation", tmp_path=tmp_path
    )

    # The whole serialised result and the on-disk snapshot are clean too.
    _assert_no_paths(_serialised(result), context="serialised result", tmp_path=tmp_path)
    snapshot = tmp_path / "experiments" / "runs" / "run-t3c" / "result.json"
    assert snapshot.exists(), "the result snapshot should have been written"
    _assert_no_paths(
        snapshot.read_text(encoding="utf-8"), context="result.json", tmp_path=tmp_path
    )


# -- error metadata routes ---------------------------------------------------


def test_workspace_exists_error_details_hold_no_absolute_path(tmp_path):
    """Re-running an id is the most reachable leak: details carried the path."""

    executor = _executor(tmp_path)
    executor.execute(_spec(), execution_id="run-t3d")

    result = executor.execute(_spec(), execution_id="run-t3d")

    assert result.status == "failed"
    assert result.error.error_code == "WORKSPACE_ALREADY_EXISTS"
    details = json.dumps(result.error.details, default=str)
    assert str(tmp_path) not in details
    _assert_no_paths(details, context="error.details", tmp_path=tmp_path)
    _assert_no_paths(_serialised(result), context="serialised result", tmp_path=tmp_path)


def test_runner_exception_message_is_not_echoed_into_the_result(tmp_path):
    """``str(exc)`` from a runner used to reach ``error.message`` verbatim."""

    class LeakyRunner(mock_module.DeterministicMockRunner):
        def run(self, context, cancel):
            raise FileNotFoundError(
                2, "No such file or directory", str(Path(context.workspace_root) / "secret.csv")
            )

    from backend.app.execution_engine import runners as runners_pkg

    runners_pkg._RUNNER_FACTORIES["deterministic-mock"] = LeakyRunner
    try:
        result = _executor(tmp_path).execute(_spec(), execution_id="run-t3e")
    finally:
        runners_pkg._RUNNER_FACTORIES["deterministic-mock"] = (
            mock_module.DeterministicMockRunner
        )

    assert result.status == "failed"
    assert result.error.error_code == "RUNNER_EXECUTION_FAILED"
    assert result.error.details["reason"] == "not_found"
    _assert_no_paths(
        _serialised(result), context="serialised result", tmp_path=tmp_path
    )

    snapshot = tmp_path / "experiments" / "runs" / "run-t3e" / "result.json"
    assert snapshot.exists()
    _assert_no_paths(
        snapshot.read_text(encoding="utf-8"), context="result.json", tmp_path=tmp_path
    )


def test_runner_preparation_exception_is_not_echoed_into_the_result(tmp_path):
    class LeakyPrepareRunner(mock_module.DeterministicMockRunner):
        def prepare(self, context, cancel):
            raise PermissionError(13, "denied", str(Path(context.workspace_root) / "inputs"))

    from backend.app.execution_engine import runners as runners_pkg

    runners_pkg._RUNNER_FACTORIES["deterministic-mock"] = LeakyPrepareRunner
    try:
        result = _executor(tmp_path).execute(_spec(), execution_id="run-t3f")
    finally:
        runners_pkg._RUNNER_FACTORIES["deterministic-mock"] = (
            mock_module.DeterministicMockRunner
        )

    assert result.status == "failed"
    assert result.error.error_code == "RUNNER_PREPARATION_FAILED"
    assert result.error.details["reason"] == "permission_denied"
    _assert_no_paths(
        _serialised(result), context="serialised result", tmp_path=tmp_path
    )


def test_unexpected_internal_failure_does_not_persist_a_traceback(tmp_path):
    """The last-resort handler used to embed a traceback, which carries paths."""

    class ExplodingRunner(mock_module.DeterministicMockRunner):
        def run(self, context, cancel):
            raise RuntimeError(f"failed under {Path(context.workspace_root)}")

    from backend.app.execution_engine import runners as runners_pkg

    runners_pkg._RUNNER_FACTORIES["deterministic-mock"] = ExplodingRunner
    try:
        result = _executor(tmp_path).execute(_spec(), execution_id="run-t3g")
    finally:
        runners_pkg._RUNNER_FACTORIES["deterministic-mock"] = (
            mock_module.DeterministicMockRunner
        )

    assert result.status == "failed"
    assert "traceback" not in (result.error.details or {})
    _assert_no_paths(
        _serialised(result), context="serialised result", tmp_path=tmp_path
    )


# -- a whole-result screen over every terminal outcome ----------------------


@pytest.mark.parametrize(
    "execution_id,expected_status",
    [
        ("run-t3h", "completed"),
        ("run-t3i", "completed"),
        ("run-t3j", "completed"),
    ],
)
def test_successful_results_also_carry_no_absolute_path(tmp_path, execution_id, expected_status):
    """Success paths must be screened too, not only failure paths."""

    result = _executor(tmp_path).execute(_spec(), execution_id=execution_id)

    assert result.status == expected_status
    _assert_no_paths(
        _serialised(result), context="serialised result", tmp_path=tmp_path
    )
    snapshot = tmp_path / "experiments" / "runs" / execution_id / "result.json"
    assert snapshot.exists()
    _assert_no_paths(
        snapshot.read_text(encoding="utf-8"), context="result.json", tmp_path=tmp_path
    )


def test_metadata_fields_are_relative():
    """Belt-and-braces: the fields that name files must stay relative."""

    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        tmp_path = Path(directory)
        result = _executor(tmp_path).execute(_spec(), execution_id="run-t3k")

        assert not Path(result.logs_reference).is_absolute()
        for artifact in result.artifacts:
            assert not Path(artifact["relative_path"]).is_absolute()
        assert "home" not in _serialised(result)


def _settings(tmp_path: Path) -> ExecutionSettings:
    raw_root = tmp_path / "data" / "raw"
    raw_root.mkdir(parents=True, exist_ok=True)
    return ExecutionSettings(
        runs_root=tmp_path / "experiments" / "runs", raw_root=raw_root
    )
