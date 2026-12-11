"""Execution context passed from orchestration to runners (Phase B).

The context is a **frozen snapshot** built during ``preparing``. A runner may read
it but cannot mutate it, which keeps the orchestration layer authoritative.

``CancelToken`` is deliberately tiny and thread-safe. It is passed to both
``prepare()`` and ``run()`` so that cooperatively cancellable preparation is
possible (correction C-1). It *cannot* interrupt a blocking call — see the
protocol documentation in :mod:`~backend.app.execution_engine.runners.base`.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.dataset import DatasetMetadata


class CancelToken:
    """A cooperative, thread-safe cancellation signal.

    This is advisory: a runner must poll :meth:`is_cancelled` at boundaries it
    controls. It cannot pre-empt arbitrary synchronous work, and Phase B never
    claims otherwise.
    """

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        """Request cancellation. Idempotent."""

        self._event.set()

    def is_cancelled(self) -> bool:
        """Whether cancellation has been requested."""

        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        """Raise ``ExecutionCancelledError`` if cancellation was requested."""

        if self._event.is_set():
            from backend.app.execution_engine.errors import ExecutionCancelledError

            raise ExecutionCancelledError(
                "Execution was cancelled.", details={"reason": "cancel_token"}
            )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"CancelToken(cancelled={self.is_cancelled()})"


class ResolvedRequirement(BaseModel):
    """One dataset requirement, resolved against the registry and the file.

    Carries the verdicts separately so a consumer can never confuse "the file
    validated" with "the dataset is training-ready".
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: str
    artifact_path: Path
    file_location: str
    fingerprint: str | None = None
    metadata: DatasetMetadata

    #: No ERROR-severity inspection issues.
    gate_passed: bool
    #: Definition confirms both feature and target roles.
    roles_resolved: bool
    feature_columns: list[str] = Field(default_factory=list)
    target_columns: list[str] = Field(default_factory=list)

    #: Warning/info issues carried forward verbatim as deviation strings.
    deviations: list[str] = Field(default_factory=list)
    #: Declared constraints recorded but not enforced in Phase B.
    constraints: dict[str, object] = Field(default_factory=dict)


class ExecutionContext(BaseModel):
    """Immutable view of everything a runner is allowed to know."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    execution_id: str
    experiment_id: str
    attempt_number: int
    spec_fingerprint: str

    workspace_root: Path
    inputs_dir: Path
    outputs_dir: Path
    logs_dir: Path
    tmp_dir: Path

    datasets: list[ResolvedRequirement] = Field(default_factory=list)
    deviations: list[str] = Field(default_factory=list)

    random_seed: int | None = None
    runtime_timeout_seconds: float
    runner_configuration: dict[str, object] = Field(default_factory=dict)

    def dataset_by_id(self, dataset_id: str) -> ResolvedRequirement | None:
        """Return the resolved requirement for ``dataset_id``, if present."""

        for requirement in self.datasets:
            if requirement.dataset_id == dataset_id:
                return requirement
        return None

    def relative_artifact(self, path: Path) -> str:
        """Return ``path`` relative to the workspace root as a POSIX string.

        Raises:
            ValueError: if the path is not inside the workspace (defensive; the
                guard module performs the authoritative check).
        """

        try:
            return Path(path).resolve().relative_to(self.workspace_root.resolve()).as_posix()
        except ValueError as exc:  # pragma: no cover - guard runs first
            raise ValueError(f"Path {path} is outside the workspace.") from exc


@dataclass
class RunnerArtifact:
    """A produced artifact, already validated against the frozen key contract.

    ``relative_path`` is always relative to the execution workspace root and
    always uses POSIX separators.
    """

    name: str
    relative_path: str
    size_bytes: int
    sha256: str
    media_type: str

    def as_dict(self) -> dict[str, object]:
        """Project onto the frozen five-key artifact dictionary (decision D-2)."""

        return {
            "name": self.name,
            "relative_path": self.relative_path,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "media_type": self.media_type,
        }


@dataclass
class RunnerOutcome:
    """What a runner reports back.

    Deliberately carries **no duration field**: the orchestrator is the sole
    authority on ``runtime_seconds`` (correction R-5), measured with
    ``time.monotonic()`` around ``runner.run()``. Diagnostic timing a runner may
    wish to report belongs inside ``resource_usage`` under an explicitly labelled
    key and is never used for the reported runtime.
    """

    status: str  # one of RunnerStatus values
    artifacts: list[RunnerArtifact] = field(default_factory=list)
    metrics: dict[str, object] | None = None
    resource_usage: dict[str, object] | None = None
    error_message: str | None = None
    error_details: dict[str, object] | None = None


__all__ = [
    "CancelToken",
    "ExecutionContext",
    "ResolvedRequirement",
    "RunnerArtifact",
    "RunnerOutcome",
]
