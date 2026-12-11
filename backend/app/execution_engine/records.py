"""Development-only execution records (Phase B).

**This is not experiment history.** Durable attempt history, restart eligibility
and provenance are the Experiment Manager's responsibility in a later phase. This
module exists only so orchestration can be inspected and tested in-process.

Guarantees
----------
* **Bounded**: at most ``capacity`` records (default 256, decision U-6).
* **FIFO eviction of terminal records only.** An in-flight record is never
  evicted; if every slot is held by in-flight records the store refuses the write
  rather than dropping live state. A refused write is **atomic**: the rejected
  record is never retained and the existing contents are left untouched.
* **Thread-safe** for a single process (``RLock``).
* **Non-durable**: everything is lost on process exit.

Result persistence is separate: see :func:`write_result_snapshot`, which writes a
best-effort ``result.json`` atomically inside the workspace.
"""

from __future__ import annotations

import json
import os
import threading
from collections import OrderedDict
from pathlib import Path

from backend.app.execution_engine.vocabulary import TERMINAL_STATES


class RecordStoreFullError(RuntimeError):
    """Raised when no evictable slot exists and the store is at capacity."""


class ExecutionRecordStore:
    """A bounded, thread-safe, in-memory map of execution results."""

    def __init__(self, capacity: int = 256) -> None:
        if capacity < 1:
            raise ValueError("capacity must be >= 1")
        self._capacity = capacity
        self._records: "OrderedDict[str, object]" = OrderedDict()
        self._lock = threading.RLock()

    @property
    def capacity(self) -> int:
        return self._capacity

    def __len__(self) -> int:
        with self._lock:
            return len(self._records)

    def __contains__(self, execution_id: object) -> bool:
        with self._lock:
            return execution_id in self._records

    def put(self, execution_id: str, result: object) -> None:
        """Insert or replace a record, evicting the oldest terminal record.

        The store is left **completely unchanged** when a write is refused, and a
        refused record never appears in the store (decision U-6).

        Raises:
            RecordStoreFullError: if a *new* record does not fit and every slot is
                held by an in-flight record.
        """

        with self._lock:
            # Replacing an existing id reuses its slot: it can never overflow the
            # store, so capacity handling must not run for it.
            if execution_id in self._records:
                self._records[execution_id] = result
                self._records.move_to_end(execution_id)
                return

            # A new record needs a free slot. Make room *before* inserting so a
            # refused write cannot leave the rejected record behind.
            if len(self._records) >= self._capacity:
                if not self._evict_oldest_terminal():
                    # Only in-flight records remain: refuse rather than drop them.
                    raise RecordStoreFullError(
                        "Execution record store is full of non-terminal records."
                    )

            self._records[execution_id] = result
            self._records.move_to_end(execution_id)

    def get(self, execution_id: str) -> object | None:
        with self._lock:
            return self._records.get(execution_id)

    def snapshot_ids(self) -> tuple[str, ...]:
        """Return record ids in insertion order (oldest first)."""

        with self._lock:
            return tuple(self._records)

    def clear(self) -> None:
        with self._lock:
            self._records.clear()

    # -- internals ----------------------------------------------------------

    def _evict_oldest_terminal(self) -> bool:
        """Remove the oldest record whose status is terminal.

        Returns ``True`` when something was evicted.
        """

        for execution_id, record in self._records.items():
            status = getattr(record, "status", None)
            if status in TERMINAL_STATES:
                del self._records[execution_id]
                return True
        return False


def write_result_snapshot(
    result: object,
    destination: Path,
) -> str | None:
    """Atomically write a result snapshot. Best effort.

    The payload is written to a temporary sibling file and moved into place with
    ``os.replace``, so a reader never observes a partial file.

    **A failure here never changes the execution outcome.** The caller keeps its
    true status and records a deviation.

    Returns:
        ``None`` on success, or a short failure reason suitable for a deviation
        string. Never raises.
    """

    try:
        payload = result.model_dump(mode="json")
        text = json.dumps(payload, indent=2, sort_keys=True, default=str)
    except Exception as exc:  # noqa: BLE001 - persistence is best effort
        return f"serialise_failed_{type(exc).__name__}"

    tmp = destination.with_name(destination.name + ".tmp")
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, destination)
        return None
    except Exception as exc:  # noqa: BLE001
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:  # pragma: no cover - cleanup of cleanup
            pass
        return f"write_failed_{type(exc).__name__}"


__all__ = [
    "ExecutionRecordStore",
    "RecordStoreFullError",
    "write_result_snapshot",
]
