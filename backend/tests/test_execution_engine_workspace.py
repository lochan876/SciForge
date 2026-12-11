"""Workspace, containment and persistence tests (Phase B).

These are the security-relevant tests: identifiers, path containment, raw-data
protection, artifact path rejection, cleanup policy and record-store bounds.
None of them executes arbitrary code.
"""

import json
import os
from pathlib import Path

import pytest

from backend.app.execution_engine import (
    ExecutionRecordStore,
    ExecutionSettings,
    ExecutionWorkspace,
    RecordStoreFullError,
    WorkspaceContainmentError,
    WorkspaceExistsError,
    WorkspaceIdError,
    write_result_snapshot,
)
from backend.app.execution_engine.guard import (
    ARTIFACT_KEYS,
    assert_logs_reference,
    assert_writable,
    build_artifact,
    resolve_artifact_path,
    validate_execution_id,
)
from backend.app.execution_engine.errors import RunnerProtocolError


def _settings(tmp_path: Path) -> ExecutionSettings:
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    return ExecutionSettings(runs_root=tmp_path / "experiments" / "runs", raw_root=raw)


# -- identifiers ------------------------------------------------------------


@pytest.mark.parametrize(
    "valid", ["run-001", "abc", "a-1", "run_0001", "run.0001", "r" * 64]
)
def test_acceptable_execution_ids(valid):
    assert validate_execution_id(valid) == valid


@pytest.mark.parametrize(
    "invalid",
    ["", "a", "..", ".", "../x", "a/b", "a\\b", "/abs", "UPPER", "a b", "x" * 65],
)
def test_unacceptable_execution_ids(invalid):
    with pytest.raises(WorkspaceIdError):
        validate_execution_id(invalid)


# -- workspace creation -----------------------------------------------------


def test_workspace_creates_the_standard_layout(tmp_path):
    workspace = ExecutionWorkspace.create("run-001", _settings(tmp_path))

    assert workspace.inputs_dir.is_dir()
    assert workspace.outputs_dir.is_dir()
    assert workspace.logs_dir.is_dir()
    assert workspace.tmp_dir.is_dir()
    assert workspace.root == tmp_path / "experiments" / "runs" / "run-001"


def test_workspace_creation_is_atomic_and_never_reuses(tmp_path):
    ExecutionWorkspace.create("run-002", _settings(tmp_path))

    with pytest.raises(WorkspaceExistsError):
        ExecutionWorkspace.create("run-002", _settings(tmp_path))


def test_existing_workspace_is_not_overwritten(tmp_path):
    settings = _settings(tmp_path)
    workspace = ExecutionWorkspace.create("run-003", settings)
    marker = workspace.outputs_dir / "sentinel.txt"
    marker.write_text("original", encoding="utf-8")

    with pytest.raises(WorkspaceExistsError):
        ExecutionWorkspace.create("run-003", settings)

    assert marker.read_text(encoding="utf-8") == "original"


def test_workspace_rejects_an_invalid_id_before_touching_disk(tmp_path):
    with pytest.raises(WorkspaceIdError):
        ExecutionWorkspace.create("../escape", _settings(tmp_path))


def test_workspace_cannot_be_created_inside_raw_data(tmp_path):
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    # Constructing settings with overlapping roots must already fail.
    with pytest.raises(Exception):
        ExecutionSettings(runs_root=raw, raw_root=raw)


# -- raw-write protection ---------------------------------------------------


def test_writing_into_raw_data_is_refused(tmp_path):
    settings = _settings(tmp_path)
    target = settings.raw_root / "ds" / "d.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x", encoding="utf-8")

    with pytest.raises(WorkspaceContainmentError):
        assert_writable(
            target,
            workspace_root=settings.runs_root,
            protected_roots=settings.protected_roots,
        )


def test_writing_outside_the_workspace_is_refused(tmp_path):
    settings = _settings(tmp_path)
    workspace = ExecutionWorkspace.create("run-004", settings)
    outside = tmp_path / "elsewhere" / "file.txt"
    outside.parent.mkdir(parents=True, exist_ok=True)

    with pytest.raises(WorkspaceContainmentError):
        assert_writable(
            outside,
            workspace_root=workspace.root,
            protected_roots=settings.protected_roots,
        )


def test_writing_inside_the_workspace_is_allowed(tmp_path):
    settings = _settings(tmp_path)
    workspace = ExecutionWorkspace.create("run-005", settings)
    target = workspace.outputs_dir / "ok.txt"

    assert (
        assert_writable(
            target,
            workspace_root=workspace.root,
            protected_roots=settings.protected_roots,
        )
        == target
    )


# -- artifact path containment ---------------------------------------------


def test_valid_artifact_path_is_accepted(tmp_path):
    settings = _settings(tmp_path)
    workspace = ExecutionWorkspace.create("run-006", settings)

    resolved = resolve_artifact_path(
        "outputs/result.csv",
        workspace_root=workspace.root,
        outputs_dir=workspace.outputs_dir,
    )

    assert resolved == (workspace.outputs_dir / "result.csv").resolve()


@pytest.mark.parametrize(
    "bad",
    [
        "/etc/passwd",
        "../escape.csv",
        "../../escape.csv",
        "outputs/../../escape.csv",
        "manifest.json",  # inside the workspace but outside outputs/
        "logs/execution.log",
    ],
)
def test_invalid_artifact_paths_are_rejected_not_rewritten(tmp_path, bad):
    settings = _settings(tmp_path)
    workspace = ExecutionWorkspace.create("run-007", settings)

    with pytest.raises(RunnerProtocolError):
        resolve_artifact_path(
            bad, workspace_root=workspace.root, outputs_dir=workspace.outputs_dir
        )


def test_symlink_escaping_the_workspace_is_rejected(tmp_path):
    settings = _settings(tmp_path)
    workspace = ExecutionWorkspace.create("run-008", settings)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.csv").write_text("secret", encoding="utf-8")

    link = workspace.outputs_dir / "link.csv"
    try:
        link.symlink_to(outside / "secret.csv")
    except OSError:  # pragma: no cover - filesystem without symlink support
        pytest.skip("symlinks are not permitted in this environment")

    with pytest.raises(RunnerProtocolError):
        resolve_artifact_path(
            "outputs/link.csv",
            workspace_root=workspace.root,
            outputs_dir=workspace.outputs_dir,
        )


def test_artifact_dictionary_has_exactly_the_frozen_keys(tmp_path):
    settings = _settings(tmp_path)
    workspace = ExecutionWorkspace.create("run-009", settings)
    target = workspace.outputs_dir / "a.csv"
    target.write_text("x,y\n1,2\n", encoding="utf-8")

    artifact = build_artifact("a", target, workspace_root=workspace.root)

    assert set(artifact) == ARTIFACT_KEYS
    assert set(artifact) == {
        "name",
        "relative_path",
        "size_bytes",
        "sha256",
        "media_type",
    }
    assert artifact["relative_path"] == "outputs/a.csv"
    assert len(artifact["sha256"]) == 64


def test_artifact_outside_the_workspace_is_rejected(tmp_path):
    settings = _settings(tmp_path)
    workspace = ExecutionWorkspace.create("run-010", settings)
    stray = tmp_path / "stray.csv"
    stray.write_text("x", encoding="utf-8")

    with pytest.raises(RunnerProtocolError):
        build_artifact("stray", stray, workspace_root=workspace.root)


def test_logs_reference_must_be_relative(tmp_path):
    settings = _settings(tmp_path)
    workspace = ExecutionWorkspace.create("run-011", settings)

    assert assert_logs_reference("logs/execution.log", workspace_root=workspace.root) == (
        "logs/execution.log"
    )
    with pytest.raises(RunnerProtocolError):
        assert_logs_reference("/var/log/x.log", workspace_root=workspace.root)
    with pytest.raises(RunnerProtocolError):
        assert_logs_reference("../escape.log", workspace_root=workspace.root)


# -- C-3: cleanup policy ----------------------------------------------------


def test_preparation_failure_removes_the_whole_workspace(tmp_path):
    workspace = ExecutionWorkspace.create("run-012", _settings(tmp_path))
    (workspace.outputs_dir / "partial.csv").write_text("x", encoding="utf-8")

    report = workspace.cleanup("preparation_failed")

    assert report.ok
    assert report.removed_workspace is True
    assert not workspace.root.exists()


def test_runtime_failure_retains_evidence_and_removes_tmp(tmp_path):
    workspace = ExecutionWorkspace.create("run-013", _settings(tmp_path))
    (workspace.outputs_dir / "pred.csv").write_text("x", encoding="utf-8")
    (workspace.tmp_dir / "scratch.bin").write_text("temp", encoding="utf-8")

    report = workspace.cleanup("failed")

    assert report.ok
    assert report.removed_tmp is True
    assert workspace.root.exists()
    assert (workspace.outputs_dir / "pred.csv").exists()
    assert not workspace.tmp_dir.exists()


def test_completed_execution_retains_everything_documented(tmp_path):
    workspace = ExecutionWorkspace.create("run-014", _settings(tmp_path))
    workspace.manifest_path.write_text("{}", encoding="utf-8")
    workspace.snapshot_path.write_text("{}", encoding="utf-8")

    report = workspace.cleanup("completed")

    assert report.ok
    assert "outputs" in report.retained
    assert "logs" in report.retained
    assert "manifest.json" in report.retained
    assert "result.json" in report.retained


def test_cleanup_failure_is_reported_not_raised(tmp_path):
    workspace = ExecutionWorkspace.create("run-015", _settings(tmp_path))
    (workspace.tmp_dir / "x").write_text("y", encoding="utf-8")

    # Make the tmp directory undeletable by replacing it with a file.
    import shutil as _shutil

    _shutil.rmtree(workspace.tmp_dir)
    workspace.tmp_dir.write_text("not a directory", encoding="utf-8")

    report = workspace.cleanup("failed")

    assert report.ok is False
    assert report.failure is not None
    assert report.deviation().startswith("cleanup:failed:")
    # Correction B-2: the reason is a bounded code, never exception text.
    assert report.failure == "not_a_directory"
    assert str(tmp_path) not in report.failure
    assert str(tmp_path) not in report.deviation()
    assert "/" not in report.failure and "\\" not in report.failure
    # The workspace itself is untouched.
    assert workspace.root.exists()


# -- R-9: records -----------------------------------------------------------


class _Record:
    def __init__(self, status: str) -> None:
        self.status = status


def test_record_store_respects_capacity_and_evicts_terminal_records():
    store = ExecutionRecordStore(capacity=3)

    store.put("a", _Record("completed"))
    store.put("b", _Record("completed"))
    store.put("c", _Record("completed"))
    assert len(store) == 3

    store.put("d", _Record("completed"))
    assert len(store) == 3
    assert "a" not in store, "the oldest terminal record is evicted first"
    assert "d" in store


def test_record_store_never_evicts_in_flight_records():
    store = ExecutionRecordStore(capacity=2)

    store.put("a", _Record("running"))
    store.put("b", _Record("preparing"))
    assert len(store) == 2
    assert "a" in store and "b" in store


def test_record_store_raises_when_full_of_in_flight_records():
    """A refused write must leave the store byte-for-byte unchanged (B-1).

    The old test only asserted the raise. It passed while the store silently
    dropped an in-flight record and kept the rejected one.
    """

    store = ExecutionRecordStore(capacity=2)
    record_a, record_b, record_c = _Record("running"), _Record("running"), _Record("running")
    store.put("a", record_a)
    store.put("b", record_b)
    before_ids = store.snapshot_ids()

    with pytest.raises(RecordStoreFullError):
        store.put("c", record_c)

    # 1. No in-flight record was lost, and both keep their original identity.
    assert store.get("a") is record_a, "in-flight record 'a' must not be evicted"
    assert store.get("b") is record_b
    # 2. The rejected record never entered the store.
    assert "c" not in store
    assert store.get("c") is None
    # 3. Capacity and insertion order are untouched.
    assert len(store) == 2
    assert store.snapshot_ids() == before_ids == ("a", "b")


def test_record_store_rejected_insertion_is_atomic_for_every_status():
    """The refusal path must not depend on the status of the rejected record."""

    for status in ("queued", "preparing", "running", "completed", "failed", "cancelled"):
        store = ExecutionRecordStore(capacity=2)
        store.put("a", _Record("running"))
        store.put("b", _Record("preparing"))

        with pytest.raises(RecordStoreFullError):
            store.put("c", _Record(status))

        assert store.snapshot_ids() == ("a", "b"), f"store changed for {status}"
        assert "c" not in store


def test_record_store_evicts_terminal_record_to_admit_new_one():
    """A terminal record is evicted (not an in-flight one) when one is available."""

    store = ExecutionRecordStore(capacity=2)
    store.put("flight", _Record("running"))
    store.put("done", _Record("completed"))

    store.put("new", _Record("running"))

    # The in-flight record survives; the terminal one was evicted.
    assert "flight" in store
    assert "done" not in store
    assert "new" in store
    assert len(store) == 2


def test_record_store_updating_an_existing_id_at_capacity_does_not_evict():
    """Replacing an existing id reuses its slot and must not trigger eviction."""

    store = ExecutionRecordStore(capacity=2)
    store.put("a", _Record("running"))
    store.put("b", _Record("completed"))
    replacement = _Record("completed")

    store.put("a", replacement)

    assert len(store) == 2
    assert store.get("a") is replacement, "the value must be replaced"
    assert store.get("b") is not None, "no other record may be evicted"
    assert store.snapshot_ids() == ("b", "a"), "an update moves the id to the end"


def test_record_store_update_at_capacity_still_works_when_all_in_flight():
    """An update is never refused, even when every slot is in-flight."""

    store = ExecutionRecordStore(capacity=2)
    store.put("a", _Record("running"))
    store.put("b", _Record("running"))

    store.put("a", _Record("failed"))  # must not raise

    assert len(store) == 2
    assert store.get("a").status == "failed"
    assert store.get("b").status == "running"


def test_record_store_eviction_is_fifo_among_terminal_records():
    """Eviction takes the oldest terminal record, not an arbitrary one."""

    store = ExecutionRecordStore(capacity=3)
    store.put("t1", _Record("completed"))
    store.put("f1", _Record("running"))
    store.put("t2", _Record("failed"))

    store.put("t3", _Record("completed"))

    # t1 is the oldest terminal record, so it goes first -- f1 is untouched.
    assert store.snapshot_ids() == ("f1", "t2", "t3")


def test_record_store_rejects_invalid_capacity():
    with pytest.raises(ValueError):
        ExecutionRecordStore(capacity=0)


def test_record_store_is_bounded_and_thread_safe_by_construction():
    """A capacity check that would fail if the store were unbounded."""

    store = ExecutionRecordStore(capacity=2)
    for index in range(50):
        store.put(f"r{index:03d}", _Record("completed"))

    assert len(store) == 2
    assert store.snapshot_ids() == ("r048", "r049")


# -- R-9: atomic snapshot ---------------------------------------------------


def test_snapshot_is_written_atomically(tmp_path):
    from backend.app.schemas.common import APIError
    from backend.app.schemas.execution import ExecutionResult

    result = ExecutionResult(
        execution_id="run-016",
        experiment_id="exp-001",
        attempt_number=1,
        status="completed",
        started_at=None,
        completed_at=None,
        dataset_metadata=[],
        implementation_details={},
        environment={},
        execution_configuration={},
        metrics=None,
        runtime_seconds=0.0,
        resource_usage=None,
        artifacts=[],
        logs_reference=None,
        deviations=[],
        error=None,
    )
    destination = tmp_path / "out" / "result.json"

    failure = write_result_snapshot(result, destination)

    assert failure is None
    assert destination.exists()
    assert json.loads(destination.read_text(encoding="utf-8"))["execution_id"] == "run-016"
    # The temporary sibling file is gone.
    assert not (tmp_path / "out" / "result.json.tmp").exists()


def test_snapshot_failure_returns_a_reason_and_does_not_raise(tmp_path):
    from backend.app.schemas.execution import ExecutionResult

    result = ExecutionResult(
        execution_id="run-017",
        experiment_id="exp-001",
        attempt_number=1,
        status="completed",
        started_at=None,
        completed_at=None,
        dataset_metadata=[],
        implementation_details={},
        environment={},
        execution_configuration={},
        metrics=None,
        runtime_seconds=None,
        resource_usage=None,
        artifacts=[],
        logs_reference=None,
        deviations=[],
        error=None,
    )
    # The destination path is itself a directory, so os.replace cannot win.
    destination = tmp_path / "blocked"
    destination.mkdir()

    failure = write_result_snapshot(result, destination)

    assert failure is not None
    assert "write_failed" in failure or "serialise_failed" in failure
