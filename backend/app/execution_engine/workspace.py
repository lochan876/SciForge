"""Execution workspace: atomic creation, layout and state-dependent cleanup.

Guarantees
----------
* **Strict ids.** A workspace name comes only from a validated execution id.
* **Atomic creation.** The leaf directory is created with ``os.mkdir`` so an
  existing directory raises rather than being silently reused.
* **No reuse, ever.** An existing workspace is an error; the engine never
  overwrites or appends to a previous run.
* **Symlink-aware containment.** Every path is resolved before it is judged.
* **State-dependent cleanup** (correction C-3):

  ======================================  ====================================
  Outcome                                 Cleanup
  ======================================  ====================================
  preparation failure / cancellation      remove the whole incomplete workspace
  runtime failure / cancellation          retain outputs, logs, manifest;
                                          remove ``tmp/``
  completed                               retain outputs, logs, manifest and
                                          the result snapshot
  ======================================  ====================================

  Removal of the workspace after a *runtime* outcome is intentionally **not**
  performed: the artifacts are the evidence that the run happened. Only the
  incomplete-workspace case is discarded.

Cleanup failures are reported to the caller, never raised over the primary
result.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from backend.app.dataset_manager.paths import is_within
from backend.app.execution_engine.errors import (
    WorkspaceContainmentError,
    WorkspaceError,
    WorkspaceExistsError,
)
from backend.app.execution_engine.guard import (
    assert_writable,
    validate_execution_id,
)
from backend.app.execution_engine.redaction import reason_code
from backend.app.execution_engine.settings import ExecutionSettings


@dataclass
class CleanupReport:
    """What cleanup actually did.

    Attributes:
        removed_workspace: The incomplete workspace was deleted in full.
        removed_tmp: Only the temporary directory was deleted.
        retained: Human-readable list of retained paths, relative to the workspace.
        failure: A bounded, path-free reason code for a cleanup problem, or
            ``None``. Never exception text: see
            :func:`~backend.app.execution_engine.redaction.reason_code`.
    """

    removed_workspace: bool = False
    removed_tmp: bool = False
    retained: tuple[str, ...] = ()
    failure: str | None = None

    @property
    def ok(self) -> bool:
        """Whether cleanup completed without error."""

        return self.failure is None

    def deviation(self) -> str | None:
        """Greppable deviation string for a cleanup failure (decision D-3).

        The shape is ``cleanup:failed:<reason>`` where ``<reason>`` is drawn from
        the bounded vocabulary in
        :mod:`backend.app.execution_engine.redaction`. It is stable across
        platforms and carries no filesystem path.
        """

        if self.failure is None:
            return None
        from backend.app.execution_engine.vocabulary import DeviationCode

        return f"{DeviationCode.CLEANUP_FAILED.value}:{self.failure}"


class ExecutionWorkspace:
    """A single execution's workspace directory.

    Construct with :meth:`create`; the constructor itself does not touch the
    filesystem.
    """

    def __init__(self, root: Path, settings: ExecutionSettings) -> None:
        self._root = root
        self._settings = settings

    # -- construction -------------------------------------------------------

    @classmethod
    def create(cls, execution_id: str, settings: ExecutionSettings) -> "ExecutionWorkspace":
        """Create a fresh workspace atomically.

        Raises:
            WorkspaceIdError: if the execution id is not acceptable.
            WorkspaceExistsError: if the workspace directory already exists.
            WorkspaceContainmentError: if the path escapes the runs root.
            WorkspaceError: if the directory or its parents cannot be created.
        """

        validate_execution_id(execution_id)

        runs_root = settings.runs_root
        root = runs_root / execution_id

        # Containment before any filesystem mutation.
        if not is_within(runs_root, root):
            raise WorkspaceContainmentError(
                "Workspace resolves outside the runs root.",
                details={"execution_id": execution_id},
            )
        assert_writable(
            root, workspace_root=runs_root, protected_roots=settings.protected_roots
        )

        try:
            runs_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise WorkspaceError(
                "Unable to create the runs root.",
                details={"reason": reason_code(exc)},
            ) from exc

        # Atomic leaf creation: os.mkdir raises if the directory exists.
        try:
            os.mkdir(root)
        except FileExistsError as exc:
            raise WorkspaceExistsError(
                "An execution workspace already exists for this id; "
                "workspaces are never reused or overwritten.",
                details={"execution_id": execution_id},
            ) from exc
        except OSError as exc:
            raise WorkspaceError(
                "Unable to create the execution workspace.",
                details={"execution_id": execution_id, "reason": reason_code(exc)},
            ) from exc

        workspace = cls(root, settings)
        try:
            workspace._create_layout()
        except OSError as exc:
            # Roll back the partially created workspace so a retry is possible.
            shutil.rmtree(root, ignore_errors=True)
            raise WorkspaceError(
                "Unable to create the workspace layout.",
                details={"execution_id": execution_id, "reason": reason_code(exc)},
            ) from exc
        return workspace

    def _create_layout(self) -> None:
        for directory in (
            self.inputs_dir,
            self.outputs_dir,
            self.logs_dir,
            self.tmp_dir,
        ):
            directory.mkdir(exist_ok=True)

    # -- paths --------------------------------------------------------------

    @property
    def root(self) -> Path:
        return self._root

    @property
    def inputs_dir(self) -> Path:
        return self._root / self._settings.inputs_dirname

    @property
    def outputs_dir(self) -> Path:
        return self._root / self._settings.outputs_dirname

    @property
    def logs_dir(self) -> Path:
        return self._root / self._settings.logs_dirname

    @property
    def tmp_dir(self) -> Path:
        return self._root / self._settings.tmp_dirname

    @property
    def manifest_path(self) -> Path:
        return self._root / "manifest.json"

    @property
    def snapshot_path(self) -> Path:
        return self._root / self._settings.snapshot_filename

    @property
    def execution_log_path(self) -> Path:
        return self.logs_dir / "execution.log"

    def logs_reference(self) -> str:
        """The ``logs_reference`` value: relative to the workspace root."""

        return "logs/execution.log"

    # -- cleanup ------------------------------------------------------------

    def cleanup(self, outcome: str) -> CleanupReport:
        """Apply the state-dependent cleanup policy (correction C-3).

        Args:
            outcome: One of ``"preparation_failed"``, ``"cancelled_before_running"``,
                ``"completed"``, ``"failed"``, ``"cancelled"``.

        Returns:
            A :class:`CleanupReport`. Failures are described in the report and
            never raised, so the primary execution outcome always survives.
        """

        report = CleanupReport()
        try:
            if outcome in {"preparation_failed", "cancelled_before_running"}:
                # The workspace is incomplete: nothing worth keeping.
                if self._root.exists():
                    shutil.rmtree(self._root)
                return CleanupReport(removed_workspace=True)

            # Runtime outcomes and completion: retain evidence, drop scratch.
            removed_tmp = self._remove_tmp()
            retained = self._retained_paths()
            return CleanupReport(removed_tmp=removed_tmp, retained=retained)
        except OSError as exc:
            # Correction B-2: never persist str(exc) -- OSError renders the
            # absolute path it failed on. Only a bounded reason code is kept.
            report.failure = reason_code(exc)
            return report

    def _remove_tmp(self) -> bool:
        if not self.tmp_dir.exists():
            return False
        shutil.rmtree(self.tmp_dir)
        return True

    def _retained_paths(self) -> tuple[str, ...]:
        retained: list[str] = []
        for label, path in (
            (self._settings.outputs_dirname, self.outputs_dir),
            (self._settings.logs_dirname, self.logs_dir),
        ):
            if path.exists():
                retained.append(label)
        if self.manifest_path.exists():
            retained.append(self.manifest_path.name)
        if self.snapshot_path.exists():
            retained.append(self.snapshot_path.name)
        return tuple(retained)


__all__ = ["CleanupReport", "ExecutionWorkspace"]
