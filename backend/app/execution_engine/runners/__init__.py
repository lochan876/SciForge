"""Runner registry (Phase B).

A single lookup point so orchestration never imports a concrete backend. Only the
deterministic mock is registered: no subprocess, container or sandbox backend
exists in this phase, and adding one requires the isolation work described in the
module README.
"""

from __future__ import annotations

from backend.app.execution_engine.errors import RunnerNotFoundError
from backend.app.execution_engine.runners.base import ExecutionRunner
from backend.app.execution_engine.runners.mock import DeterministicMockRunner
from backend.app.execution_engine.vocabulary import RunnerKind

#: Factories for every available runner. Phase B registers exactly one.
_RUNNER_FACTORIES: dict[str, type[DeterministicMockRunner]] = {
    RunnerKind.DETERMINISTIC_MOCK.value: DeterministicMockRunner,
}

#: The runner used when a caller does not name one.
DEFAULT_RUNNER_ID = RunnerKind.DETERMINISTIC_MOCK.value


def available_runners() -> tuple[str, ...]:
    """Return the ids of every registered runner."""

    return tuple(sorted(_RUNNER_FACTORIES))


def get_runner(runner_id: str | None = None, **options: object) -> ExecutionRunner:
    """Construct a runner by id.

    Args:
        runner_id: Registered id; defaults to :data:`DEFAULT_RUNNER_ID`.
        options: Keyword options forwarded to the runner constructor.

    Raises:
        RunnerNotFoundError: if the id is not registered.
    """

    resolved = runner_id or DEFAULT_RUNNER_ID
    factory = _RUNNER_FACTORIES.get(resolved)
    if factory is None:
        raise RunnerNotFoundError(
            f"No runner is registered under '{resolved}'.",
            details={
                "runner_id": resolved,
                "available": list(available_runners()),
            },
        )
    return factory(**options)


__all__ = [
    "DEFAULT_RUNNER_ID",
    "DeterministicMockRunner",
    "ExecutionRunner",
    "available_runners",
    "get_runner",
]
