"""Runner protocol and shared result types (Phase B).

The protocol is the seam between orchestration and any execution backend. Phase B
ships exactly one implementation, :class:`DeterministicMockRunner`, and executes
no generated code.

Cancellation during preparation (correction C-1)
------------------------------------------------
``prepare`` receives the cancellation token::

    prepare(context, cancel)

so a runner can abandon preparation cooperatively. **This is cooperative only.**
A blocking call inside ``prepare`` (a synchronous download, a long parse) cannot
be pre-empted from another thread through this token. Phase B therefore claims
*cooperative, boundary-checked* cancellation during preparation -- not
interruptibility.

Runtime measurement (correction R-5)
------------------------------------
``RunnerOutcome`` carries **no duration**. The orchestrator owns
``time.monotonic()`` around :meth:`ExecutionRunner.run`. A runner wishing to
report diagnostic timing puts it in ``resource_usage`` under
``runner_reported_duration``, where it is never used for the reported runtime.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from backend.app.execution_engine.context import (
    CancelToken,
    ExecutionContext,
    RunnerOutcome,
)


@runtime_checkable
class ExecutionRunner(Protocol):
    """Interface every execution backend must satisfy.

    Implementations must be cheap to construct and must not start work in
    ``__init__``; all preparation belongs in :meth:`prepare`.
    """

    #: Stable identifier used to select this runner.
    runner_id: str

    def prepare(self, context: ExecutionContext, cancel: CancelToken) -> None:
        """Prepare the backend inside the ``preparing`` state.

        Runs *before* the lifecycle enters ``running``. Implementations should
        poll ``cancel.is_cancelled()`` at natural boundaries and return early, or
        raise, when cancellation is requested.

        Args:
            context: Frozen execution context; must not be mutated.
            cancel: Cooperative cancellation signal.

        Raises:
            Any exception is treated as a runner preparation failure and maps to
            ``failed`` from ``preparing``, never to ``running``.
        """
        ...

    def run(self, context: ExecutionContext, cancel: CancelToken) -> RunnerOutcome:
        """Execute, returning one of the four permitted runner outcomes.

        Called only while the lifecycle is ``running``.

        Returns:
            A :class:`RunnerOutcome` whose ``status`` is one of
            ``succeeded``, ``failed``, ``cancelled``, ``timed_out``.
        """
        ...

    def terminate(self, context: ExecutionContext) -> None:
        """Best-effort resource release after ``run`` returns or raises.

        Must not raise. Called exactly once per execution that reached
        ``running``.
        """
        ...


__all__ = ["ExecutionRunner"]
