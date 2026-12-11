"""Logging, environment metadata and runtime measurement (Phase B).

Environment metadata is **conservative by construction** (correction R-10):

* it is assembled from an explicit allow-list of *computed* values;
* ``os.environ`` is never read for the payload, in whole or in part;
* no usernames, hostnames, IP addresses, home paths, tokens or credentials;
* a probe that fails contributes **nothing** rather than a guessed placeholder.

Runtime measurement is owned here (correction R-5) so exactly one module reads
``time.monotonic()``.
"""

from __future__ import annotations

import logging
import os
import platform
import sys
import time
from contextlib import contextmanager
from typing import Iterator

from backend.app.execution_engine.vocabulary import ExecutionMode

#: Logger used by every Execution Engine module.
LOGGER_NAME = "sciforge.execution_engine"

#: Engine version reported in metadata.
ENGINE_VERSION = "0.1.0"


def get_logger() -> logging.Logger:
    """Return the module logger. Never configures handlers (the app does that)."""

    return logging.getLogger(LOGGER_NAME)


def configure_file_logging(log_path, *, level: int = logging.INFO) -> logging.Handler:
    """Attach a file handler for one execution's log.

    The logger's own level is lowered if necessary: without this, records below
    the inherited root level would be discarded before reaching any handler.

    Callers are responsible for removing the handler in a ``finally`` block.
    """

    logger = get_logger()
    if logger.level == logging.NOTSET or logger.level > level:
        logger.setLevel(level)
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setLevel(level)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    logger.addHandler(handler)
    return handler


class RwmTimer:
    """Wall-clock measurement owned solely by the orchestrator.

    Uses ``time.monotonic()``, so it is immune to system clock changes.
    """

    def __init__(self) -> None:
        self._started_at: float | None = None
        self._stopped_at: float | None = None

    def start(self) -> None:
        """Start the clock. Idempotent: a second call is ignored."""

        if self._started_at is None:
            self._started_at = time.monotonic()

    def stop(self) -> None:
        """Stop the clock. Idempotent."""

        if self._started_at is not None and self._stopped_at is None:
            self._stopped_at = time.monotonic()

    @property
    def elapsed(self) -> float | None:
        """Elapsed seconds, or ``None`` if the clock never started.

        A genuine zero-duration run returns ``0.0``; an unmeasured run returns
        ``None``. The two are never conflated.
        """

        if self._started_at is None:
            return None
        end = self._stopped_at if self._stopped_at is not None else time.monotonic()
        return max(0.0, end - self._started_at)

    @property
    def started(self) -> bool:
        return self._started_at is not None


@contextmanager
def measured(timer: RwmTimer) -> Iterator[RwmTimer]:
    """Context manager that always stops the timer, even on exception."""

    timer.start()
    try:
        yield timer
    finally:
        timer.stop()


def _probe(read_value) -> str | None:
    """Run a metadata probe, discarding any failure instead of guessing."""

    try:
        value = read_value()
    except Exception:  # noqa: BLE001 - probing must never break an execution
        return None
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def collect_environment_metadata(
    *,
    runner_id: str | None = None,
    execution_mode: ExecutionMode | str = ExecutionMode.MOCK,
) -> dict[str, object]:
    """Build the conservative ``ExecutionResult.environment`` payload.

    Only computed, non-sensitive facts are included. Missing probes are omitted
    entirely -- never replaced with ``None``, ``"unknown"`` or a guess.
    """

    mode = (
        execution_mode.value
        if isinstance(execution_mode, ExecutionMode)
        else str(execution_mode)
    )

    payload: dict[str, object] = {"execution_mode": mode, "engine_version": ENGINE_VERSION}
    if runner_id:
        payload["runner_id"] = runner_id

    probes: dict[str, tuple[object, str]] = {
        "python_version": (lambda: platform.python_version(), "python_version"),
        "python_implementation": (lambda: platform.python_implementation(), "impl"),
        "platform_system": (lambda: platform.system(), "system"),
        "platform_machine": (lambda: platform.machine(), "machine"),
        "platform_release": (lambda: platform.release(), "release"),
        "byteorder": (lambda: sys.byteorder, "byteorder"),
    }
    for key, (read, _label) in probes.items():
        value = _probe(read)
        if value is not None:
            payload[key] = value

    # Deliberately NOT read: os.environ, os.getlogin(), socket.gethostname(),
    # Path.home(), os.getcwd(). They leak identity or location for no benefit.
    _ = os  # keep the import meaningful for readers scanning for env access

    payload["clock"] = "time.monotonic"
    return payload


__all__ = [
    "ENGINE_VERSION",
    "LOGGER_NAME",
    "RwmTimer",
    "collect_environment_metadata",
    "configure_file_logging",
    "get_logger",
    "measured",
]
