"""Safe dataset identifiers and path containment checks.

Three guarantees are provided here:

1. **Dataset ids** are restricted to a conservative pattern and cannot contain path
   separators, so an id can never be interpreted as a path fragment.
2. **Containment** is checked on *resolved* paths (``Path.resolve()``), so symlinks
   pointing outside the root are rejected rather than followed.
3. **Raw-data write blocking** compares resolved targets against resolved raw roots.

All checks are application-level. They prevent accidental or careless writes by
Dataset Manager code; they do not make the filesystem read-only for other processes.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

from backend.app.dataset_manager.errors import (
    DatasetRootEscapeError,
    InvalidDatasetIdError,
    PathTraversalError,
    RawDataWriteBlockedError,
)

#: Conservative pattern for dataset identifiers: lower-case, dot/underscore/hyphen.
DATASET_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,63}$")

#: Characters that must never appear in a definition-provided relative path.
_FORBIDDEN_PATH_FRAGMENTS = ("..",)


def validate_dataset_id(dataset_id: str) -> str:
    """Validate a dataset id and return it unchanged.

    Raises:
        InvalidDatasetIdError: if the id is empty, too long, contains path
            separators, or otherwise violates :data:`DATASET_ID_PATTERN`.
    """

    if not isinstance(dataset_id, str) or not dataset_id:
        raise InvalidDatasetIdError(
            "Dataset id must be a non-empty string.",
            details={"dataset_id": repr(dataset_id)},
        )
    if dataset_id in {".", ".."}:
        raise InvalidDatasetIdError(
            "Dataset id must not be a path traversal fragment.",
            details={"dataset_id": dataset_id},
        )
    if "/" in dataset_id or "\\" in dataset_id:
        raise InvalidDatasetIdError(
            "Dataset id must not contain path separators.",
            details={"dataset_id": dataset_id},
        )
    if not DATASET_ID_PATTERN.match(dataset_id):
        raise InvalidDatasetIdError(
            "Dataset id must match ^[a-z0-9][a-z0-9_.-]{1,63}$ "
            "(lower-case letters, digits, dot, underscore, hyphen).",
            details={"dataset_id": dataset_id, "pattern": DATASET_ID_PATTERN.pattern},
        )
    return dataset_id


def is_within(root: Path | str, candidate: Path | str) -> bool:
    """Return ``True`` when ``candidate`` resolves to a path inside ``root``.

    Both arguments are resolved first, so a symlink is judged by its target. This
    is the single containment implementation used across the module.
    """

    resolved_root = Path(root).resolve()
    resolved_candidate = Path(candidate).resolve()
    try:
        resolved_candidate.relative_to(resolved_root)
    except ValueError:
        return False
    return True


def resolve_dataset_directory(raw_root: Path | str, dataset_id: str) -> Path:
    """Resolve ``<raw_root>/<dataset_id>`` and require it to stay inside the root.

    The dataset-id component is validated and then resolved, so a *symlinked
    dataset directory* pointing outside the raw root is rejected here rather than
    merely filtered later at the file level.

    Args:
        raw_root: Configured raw-data root.
        dataset_id: Registered dataset id.

    Returns:
        The resolved dataset directory (which may not exist yet).

    Raises:
        InvalidDatasetIdError: if the id is not a legal dataset id.
        DatasetRootEscapeError: if the directory resolves outside ``raw_root``.
    """

    validate_dataset_id(dataset_id)
    root_path = Path(raw_root)
    candidate = (root_path / dataset_id).resolve()
    if not is_within(root_path, candidate):
        raise DatasetRootEscapeError(
            "Dataset directory resolves outside the raw-data root "
            "(symlinked dataset directories are not permitted).",
            details={
                "dataset_id": dataset_id,
                "raw_root": str(root_path.resolve()),
                "resolved": str(candidate),
            },
        )
    return candidate


def relative_to_root(path: Path | str, root: Path | str) -> str:
    """Return ``path`` relative to ``root`` as a POSIX string.

    Raises:
        PathTraversalError: if the path is not inside the root. Returning an
            absolute path here would silently leak locations outside the root.
    """

    resolved_path = Path(path).resolve()
    resolved_root = Path(root).resolve()
    try:
        return resolved_path.relative_to(resolved_root).as_posix()
    except ValueError as exc:
        raise PathTraversalError(
            "Resolved path is not inside the permitted root.",
            details={"path": str(resolved_path), "root": str(resolved_root)},
        ) from exc


def resolve_within_root(root: Path | str, relative_path: str | Path) -> Path:
    """Resolve ``relative_path`` under ``root``, rejecting escapes.

    The input must be a relative path that does not contain ``..`` segments. The
    resolved result must remain inside the resolved root, which also rejects
    symlinks that point elsewhere.

    Raises:
        PathTraversalError: if the path is absolute, contains ``..``, or resolves
            outside of ``root``.
    """

    root_path = Path(root)
    raw = Path(relative_path)

    if raw.is_absolute():
        raise PathTraversalError(
            "Dataset paths must be relative to the dataset root.",
            details={"path": str(relative_path), "root": str(root_path)},
        )

    if any(part in _FORBIDDEN_PATH_FRAGMENTS for part in raw.parts):
        raise PathTraversalError(
            "Dataset paths must not contain '..' segments.",
            details={"path": str(relative_path), "root": str(root_path)},
        )

    resolved = (root_path / raw).resolve()
    if not is_within(root_path, resolved):
        raise PathTraversalError(
            "Dataset path resolves outside of the permitted root "
            "(this includes symlinks that escape the root).",
            details={"path": str(relative_path), "root": str(root_path)},
        )
    return resolved


def ensure_not_raw_data_root(
    target: Path | str,
    raw_roots: Iterable[Path | str],
) -> None:
    """Refuse any target that resolves inside a raw-data root.

    Only *existing* portions of the path are resolved by ``Path.resolve()``; a
    non-existent file under the raw root still resolves lexically into the root,
    so prospective writes are blocked too.

    Raises:
        RawDataWriteBlockedError: if the target is inside any raw root.
    """

    candidate = Path(target)
    for raw_root in raw_roots:
        if is_within(Path(raw_root), candidate):
            raise RawDataWriteBlockedError(
                "The Dataset Manager does not write inside raw-data roots; "
                "raw datasets must remain unmodified.",
                details={
                    "target": str(candidate),
                    "raw_root": str(Path(raw_root).resolve()),
                },
            )


def glob_within_root(root: Path | str, pattern: str) -> list[Path]:
    """Expand a glob pattern and keep only results that resolve inside ``root``.

    Individual results are filtered, so a symlink inside the root that points out
    of it is dropped even though the pattern itself was relative.

    Raises:
        PathTraversalError: if the pattern is absolute or contains ``..``.
    """

    pattern_path = Path(pattern)
    if pattern_path.is_absolute():
        raise PathTraversalError(
            "Dataset glob patterns must be relative.",
            details={"pattern": pattern},
        )
    if any(part in _FORBIDDEN_PATH_FRAGMENTS for part in pattern_path.parts):
        raise PathTraversalError(
            "Dataset glob patterns must not contain '..' segments.",
            details={"pattern": pattern},
        )

    root_path = Path(root)
    results: list[Path] = []
    for match in sorted(root_path.glob(pattern)):
        if is_within(root_path, match):
            results.append(match)
    return results


__all__ = [
    "DATASET_ID_PATTERN",
    "ensure_not_raw_data_root",
    "glob_within_root",
    "is_within",
    "relative_to_root",
    "resolve_dataset_directory",
    "resolve_within_root",
    "validate_dataset_id",
]
