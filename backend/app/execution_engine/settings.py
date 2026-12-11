"""Configuration for the Execution Engine (Phase B).

Plain, injectable settings with filesystem defaults, mirroring the Dataset Manager
convention. Nothing is read from environment variables: shared configuration is
owned by ``backend/app/core/``, which is still empty.
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.dataset_manager.paths import is_within

#: Repository root inferred from this file: backend/app/execution_engine -> repo root.
_REPO_ROOT = Path(__file__).resolve().parents[3]

#: Conservative pattern for execution identifiers.
#:
#: Same discipline as dataset ids: lower-case, no separators, no traversal
#: fragments. An execution id becomes a directory name, so it must be impossible
#: to interpret as a path.
EXECUTION_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,63}$")

#: Default wall-clock budget for the running phase, in seconds (decision U-5).
DEFAULT_RUNTIME_TIMEOUT_SECONDS = 300

#: Default capacity of the development-only in-memory record store (decision U-6).
DEFAULT_RECORD_CAPACITY = 256


class ExecutionSettings(BaseModel):
    """Filesystem roots, limits and store capacity for the Execution Engine.

    Attributes:
        runs_root: Root under which per-execution workspaces are created. Must be
            disjoint from the Dataset Manager raw root.
        raw_root: Raw-data root that the engine must never write into. Mirrors
            ``DatasetManagerSettings.raw_root`` so containment can be asserted
            without constructing a Dataset Manager.
        runtime_timeout_seconds: Wall-clock budget for ``running`` only.
            Preparation time is excluded by design.
        record_capacity: Maximum records held by the in-memory store.
        snapshot_filename: Name of the best-effort result snapshot in a workspace.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    runs_root: Path = Field(default=_REPO_ROOT / "experiments" / "runs")
    raw_root: Path = Field(default=_REPO_ROOT / "data" / "raw")

    runtime_timeout_seconds: float = Field(
        default=DEFAULT_RUNTIME_TIMEOUT_SECONDS, gt=0, le=86_400
    )
    record_capacity: int = Field(default=DEFAULT_RECORD_CAPACITY, ge=1, le=100_000)
    snapshot_filename: str = Field(default="result.json", min_length=1)

    #: Reserved subdirectory names inside a workspace.
    inputs_dirname: str = "inputs"
    outputs_dirname: str = "outputs"
    logs_dirname: str = "logs"
    tmp_dirname: str = "tmp"

    @field_validator("runs_root", "raw_root")
    @classmethod
    def _expand_path(cls, value: Path) -> Path:
        expanded = Path(value).expanduser()
        if not str(expanded):
            raise ValueError("Path must not be empty.")
        return expanded

    @field_validator("snapshot_filename")
    @classmethod
    def _validate_snapshot_name(cls, value: str) -> str:
        """The snapshot must be a bare filename, never a path."""

        if "/" in value or "\\" in value or value in {".", ".."}:
            raise ValueError("snapshot_filename must be a bare file name.")
        return value

    @model_validator(mode="after")
    def _validate_root_separation(self) -> "ExecutionSettings":
        """Enforce that the runs root can never overlap the raw-data root.

        This is asserted at construction time so that no execution can ever be
        created inside ``data/raw``, and no raw dataset can live inside a
        workspace root.
        """

        runs = self.runs_root.resolve()
        raw = self.raw_root.resolve()
        if runs == raw:
            raise ValueError("runs_root and raw_root must be different directories.")
        if is_within(raw, runs) or is_within(runs, raw):
            raise ValueError("runs_root and raw_root must not contain one another.")
        return self

    @property
    def protected_roots(self) -> tuple[Path, ...]:
        """Roots that must never be written to."""

        return (self.raw_root,)

    def workspace_path(self, execution_id: str) -> Path:
        """Return the workspace directory for ``execution_id`` (not created)."""

        return self.runs_root / execution_id


__all__ = [
    "DEFAULT_RECORD_CAPACITY",
    "DEFAULT_RUNTIME_TIMEOUT_SECONDS",
    "EXECUTION_ID_PATTERN",
    "ExecutionSettings",
]
