"""Deterministic mock runner (Phase B).

This runner proves the orchestration plumbing. It executes **no** generated code,
starts no subprocess, opens no network connection, and trains nothing.

What it does:

* checks cancellation at every boundary it controls (correction C-1);
* waits in short slices so cancellation and timeouts are observable;
* writes deterministic artifacts derived only from the context;
* optionally fails, hangs or emits extra artifacts, so tests can drive every
  branch without touching real work.

Reporting (correction R-1): the runner never claims training happened. Anything it
reports goes into ``resource_usage`` under explicitly namespaced keys, and the
orchestrator separately records ``execution_mode="mock"``.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from backend.app.execution_engine.context import (
    CancelToken,
    ExecutionContext,
    RunnerArtifact,
    RunnerOutcome,
)
from backend.app.execution_engine.runners.base import ExecutionRunner
from backend.app.execution_engine.vocabulary import RunnerKind, RunnerStatus

#: Maximum time to wait between cancellation checks, in seconds.
_POLL_SLICE_SECONDS = 0.01


class DeterministicMockRunner:
    """A deterministic, in-process, cancellation-aware mock runner."""

    runner_id: str = RunnerKind.DETERMINISTIC_MOCK.value

    def __init__(
        self,
        *,
        fail_prepare: bool = False,
        fail_run: bool = False,
        hang_seconds: float = 0.0,
        emit_artifact: bool = True,
        synthetic_metrics: bool = False,
        extra_artifact_path: str | None = None,
    ) -> None:
        """
        Args:
            fail_prepare: Raise from :meth:`prepare`.
            fail_run: Report ``failed`` from :meth:`run`.
            hang_seconds: Seconds to wait in :meth:`run` before returning. The
                orchestrator's timeout applies independently.
            emit_artifact: Write a deterministic ``outputs/predictions.csv``.
            synthetic_metrics: When true, return obviously synthetic metrics.
                Defaults to ``False`` so ``ExecutionResult.metrics`` stays
                ``None`` (correction R-1).
            extra_artifact_path: Absolute or escaping path to declare as an
                artifact, to test that the guard rejects it.
        """

        self._fail_prepare = fail_prepare
        self._fail_run = fail_run
        self._hang_seconds = max(0.0, float(hang_seconds))
        self._emit_artifact = emit_artifact
        self._synthetic_metrics = synthetic_metrics
        self._extra_artifact_path = extra_artifact_path

        # Observable state for tests.
        self.prepared = False
        self.ran = False
        self.terminated = False
        self.prepare_cancelled = False
        self.run_cancelled = False
        self.timed_out = False
        self.preparation_started_at: float | None = None

    # -- protocol -----------------------------------------------------------

    def prepare(self, context: ExecutionContext, cancel: CancelToken) -> None:
        """Check cancellation, then mark prepared.

        Raises:
            RuntimeError: when constructed with ``fail_prepare=True``.
        """

        self.preparation_started_at = time.monotonic()

        # Boundary 1: before doing anything at all.
        if cancel.is_cancelled():
            self.prepare_cancelled = True
            return

        if self._fail_prepare:
            raise RuntimeError("mock runner was configured to fail during preparation")

        # Boundary 2: after the (trivial) preparation work.
        if cancel.is_cancelled():
            self.prepare_cancelled = True
            return

        self.prepared = True

    def run(self, context: ExecutionContext, cancel: CancelToken) -> RunnerOutcome:
        """Wait (briefly), check cancellation, then emit artifacts.

        Returns one of the four permitted runner statuses. A cancel observed here
        yields ``cancelled`` with no error message: cancellation is not failure.
        """

        self.ran = True

        waited = self._wait(context, cancel)
        if waited == "cancelled":
            self.run_cancelled = True
            return RunnerOutcome(status=RunnerStatus.CANCELLED.value)
        if waited == "timed_out":
            # The mock honours the context runtime budget cooperatively and
            # reports the fourth permitted runner status (C-2).
            self.timed_out = True
            return RunnerOutcome(
                status=RunnerStatus.TIMED_OUT.value,
                error_message="mock runner exceeded its runtime budget",
                error_details={"runner_id": self.runner_id},
            )

        if self._fail_run:
            return RunnerOutcome(
                status=RunnerStatus.FAILED.value,
                error_message="mock runner was configured to fail during execution",
                error_details={"runner_id": self.runner_id},
            )

        if cancel.is_cancelled():  # pragma: no cover - boundary after wait
            self.run_cancelled = True
            return RunnerOutcome(status=RunnerStatus.CANCELLED.value)

        artifacts = self._write_artifacts(context)

        return RunnerOutcome(
            status=RunnerStatus.SUCCEEDED.value,
            artifacts=artifacts,
            metrics=self._metrics(),
            resource_usage={
                # Diagnostic only. The orchestrator measures the real runtime.
                "runner_reported_duration": 0.0,
                "runner_id": self.runner_id,
                "training_performed": False,
            },
        )

    def terminate(self, context: ExecutionContext) -> None:
        """Mark terminated. Never raises."""

        self.terminated = True

    # -- internals ----------------------------------------------------------

    def _wait(self, context: ExecutionContext, cancel: CancelToken) -> str:
        """Wait in short slices, checking cancellation and the runtime budget.

        The wait ends at whichever comes first: ``hang_seconds`` elapsing
        normally, cancellation, or the context's ``runtime_timeout_seconds``
        budget. The budget check is cooperative -- the mock polls it, which is
        exactly the level of guarantee Phase B claims.

        Returns:
            ``"ok"``, ``"cancelled"`` or ``"timed_out"``.
        """

        budget = float(context.runtime_timeout_seconds)
        started = time.monotonic()
        work_deadline = started + self._hang_seconds
        budget_deadline = started + budget

        while True:
            if cancel.is_cancelled():
                return "cancelled"
            now = time.monotonic()
            if now >= budget_deadline:
                return "timed_out"
            if now >= work_deadline:
                return "ok"
            time.sleep(min(_POLL_SLICE_SECONDS, work_deadline - now, budget_deadline - now))

    def _write_artifacts(self, context: ExecutionContext) -> list[RunnerArtifact]:
        """Write deterministic artifacts into ``outputs/``.

        Content is derived from the execution id only, so two runs with the same
        id and context produce byte-identical output.
        """

        artifacts: list[RunnerArtifact] = []

        if self._emit_artifact:
            payload = self._deterministic_payload(context)
            target = Path(context.outputs_dir) / "predictions.csv"
            target.write_text(payload, encoding="utf-8")
            digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            relative = target.relative_to(Path(context.workspace_root)).as_posix()
            artifacts.append(
                RunnerArtifact(
                    name="predictions",
                    relative_path=relative,
                    size_bytes=len(payload.encode("utf-8")),
                    sha256=digest,
                    media_type="text/csv",
                )
            )

        if self._extra_artifact_path is not None:
            # Deliberately unvalidated: the orchestrator must reject this.
            artifacts.append(
                RunnerArtifact(
                    name="illegal",
                    relative_path=self._extra_artifact_path,
                    size_bytes=0,
                    sha256="0" * 64,
                    media_type="application/octet-stream",
                )
            )

        return artifacts

    @staticmethod
    def _deterministic_payload(context: ExecutionContext) -> str:
        seed = context.random_seed if context.random_seed is not None else 0
        lines = ["y_pred"]
        for index in range(3):
            value = (index + seed) % 7
            lines.append(str(value))
        return "\n".join(lines) + "\n"

    def _metrics(self) -> dict[str, object] | None:
        """Synthetic metrics, only when explicitly requested (correction R-1)."""

        if not self._synthetic_metrics:
            return None
        return {
            "synthetic": True,
            "note": "synthetic value produced by the mock runner; not a measurement",
        }


__all__ = ["DeterministicMockRunner"]


#: Type assertion: the mock satisfies the protocol.
_PROTOCOL_CHECK: ExecutionRunner = DeterministicMockRunner()
