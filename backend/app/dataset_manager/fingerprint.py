"""Streaming SHA-256 fingerprints of raw dataset files.

Phase A fingerprints raw bytes only. A logical *content* fingerprint (order-aware,
format-independent) is deliberately deferred: it needs decisions about canonical
float/datetime serialisation that belong with the preparation pipeline, and
preparation run ids (which must combine the source fingerprint with definition and
plan fingerprints) do not exist yet. Composite file-set fingerprints are likewise
deferred until multi-file layouts are supported.

Fingerprints here are read-only: files are opened ``"rb"`` and never written.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from backend.app.dataset_manager.errors import DatasetFileNotFoundError

#: Read size used while streaming a hash. Bounded so large files never load fully.
DEFAULT_CHUNK_SIZE = 1024 * 1024

#: Prefix identifying the fingerprint scheme, stored alongside the digest so that a
#: future scheme change is distinguishable in existing records.
FINGERPRINT_ALGORITHM = "sha256"


def file_fingerprint(
    path: Path | str,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> str:
    """Return ``sha256:<hexdigest>`` for a file, computed by streaming.

    Args:
        path: File to hash. Must exist and be a regular file.
        chunk_size: Read size in bytes; must be positive.

    Raises:
        DatasetFileNotFoundError: if the path is missing or not a regular file.
        ValueError: if ``chunk_size`` is not positive.
    """

    if chunk_size < 1:
        raise ValueError("chunk_size must be >= 1.")

    file_path = Path(path)
    if not file_path.is_file():
        raise DatasetFileNotFoundError(
            "Cannot fingerprint a dataset file that does not exist.",
            details={"path": str(file_path)},
        )

    digest = hashlib.sha256()
    with open(file_path, "rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return f"{FINGERPRINT_ALGORITHM}:{digest.hexdigest()}"


def verify_fingerprint(path: Path | str, expected: str) -> bool:
    """Whether a file matches an expected ``sha256:<hexdigest>`` value."""

    return file_fingerprint(path) == expected


__all__ = [
    "DEFAULT_CHUNK_SIZE",
    "FINGERPRINT_ALGORITHM",
    "file_fingerprint",
    "verify_fingerprint",
]
