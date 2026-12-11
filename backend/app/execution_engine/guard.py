"""Single containment implementation for the Execution Engine (Phase B).

Everything here delegates to the already-audited Dataset Manager path helpers
rather than re-implementing containment logic:

* :func:`~backend.app.dataset_manager.paths.is_within` -- resolved-path membership
* :func:`~backend.app.dataset_manager.paths.resolve_within_root` -- traversal-safe join
* :func:`~backend.app.dataset_manager.paths.relative_to_root` -- never leaks absolutes
* :func:`~backend.app.dataset_manager.paths.ensure_not_raw_data_root` -- write refusal

**Security scope.** These checks protect the filesystem *layout* from the
orchestrator and from a misbehaving runner's *reported paths*. They do not
sandbox a runner. Phase B executes no arbitrary code, so there is nothing to
sandbox; a future isolated backend must not rely on this module for isolation.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from backend.app.dataset_manager.paths import (
    ensure_not_raw_data_root,
    is_within,
    relative_to_root,
    resolve_within_root,
)
from backend.app.execution_engine.errors import (
    RunnerProtocolError,
    WorkspaceContainmentError,
)
from backend.app.execution_engine.settings import EXECUTION_ID_PATTERN

#: Media type used when an artifact has no better declaration.
DEFAULT_MEDIA_TYPE = "application/octet-stream"

#: The frozen artifact key set (decision D-2). No other key may be emitted.
ARTIFACT_KEYS: frozenset[str] = frozenset(
    {"name", "relative_path", "size_bytes", "sha256", "media_type"}
)

_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


# -- identifiers ------------------------------------------------------------


def validate_execution_id(execution_id: str) -> str:
    """Validate an execution id and return it unchanged.

    The id becomes a directory name, so it must be impossible to read as a path.

    Raises:
        WorkspaceIdError: if the id is empty, too long, contains a separator or
            traversal fragment, or violates ``EXECUTION_ID_PATTERN``.
    """

    from backend.app.execution_engine.errors import WorkspaceIdError

    if not isinstance(execution_id, str) or not execution_id:
        raise WorkspaceIdError(
            "Execution id must be a non-empty string.",
            details={"execution_id": repr(execution_id)},
        )
    if execution_id in {".", ".."}:
        raise WorkspaceIdError(
            "Execution id must not be a path traversal fragment.",
            details={"execution_id": execution_id},
        )
    if "/" in execution_id or "\\" in execution_id:
        raise WorkspaceIdError(
            "Execution id must not contain path separators.",
            details={"execution_id": execution_id},
        )
    if not EXECUTION_ID_PATTERN.match(execution_id):
        raise WorkspaceIdError(
            "Execution id must match ^[a-z0-9][a-z0-9_.-]{2,63}$ "
            "(lower-case letters, digits, dot, underscore, hyphen).",
            details={
                "execution_id": execution_id,
                "pattern": EXECUTION_ID_PATTERN.pattern,
            },
        )
    return execution_id


# -- write targets ----------------------------------------------------------


def assert_writable(target: Path, *, workspace_root: Path, protected_roots: tuple[Path, ...]) -> Path:
    """Assert that ``target`` may be written.

    Two independent checks:

    1. the target must not resolve inside any protected (raw-data) root;
    2. the target must resolve inside ``workspace_root``.

    Raises:
        WorkspaceContainmentError: if either check fails.
    """

    try:
        ensure_not_raw_data_root(target, protected_roots)
    except Exception as exc:  # RawDataWriteBlockedError and subclasses
        raise WorkspaceContainmentError(
            "Refusing to write inside a raw-data root; raw datasets are read-only.",
            details={"reason": "raw_data_root"},
        ) from exc

    if not is_within(workspace_root, target):
        raise WorkspaceContainmentError(
            "Refusing to write outside the execution workspace.",
            details={"reason": "outside_workspace"},
        )
    return target


def resolve_artifact_path(
    relative_path: str,
    *,
    workspace_root: Path,
    outputs_dir: Path,
) -> Path:
    """Resolve a runner-declared artifact path, rejecting escapes.

    ``relative_path`` is relative to the **workspace root**. Absolute paths,
    ``..`` segments and symlinks that escape are all rejected. Invalid paths are
    never silently rewritten or clamped.

    Raises:
        RunnerProtocolError: if the path is absolute, escapes the workspace, or
            resolves outside ``outputs_dir``.
    """

    candidate = Path(relative_path)
    if candidate.is_absolute():
        raise RunnerProtocolError(
            "Artifact paths must be relative to the execution workspace.",
            details={"relative_path": relative_path},
        )
    if any(part in {".."} for part in candidate.parts):
        raise RunnerProtocolError(
            "Artifact paths must not contain '..' segments.",
            details={"relative_path": relative_path},
        )

    try:
        resolved = resolve_within_root(workspace_root, relative_path)
    except Exception as exc:
        raise RunnerProtocolError(
            "Artifact path resolves outside the execution workspace.",
            details={"relative_path": relative_path},
        ) from exc

    if not is_within(outputs_dir, resolved):
        raise RunnerProtocolError(
            "Artifacts must be written inside the workspace outputs directory.",
            details={"relative_path": relative_path},
        )
    return resolved


def assert_logs_reference(relative_path: str, *, workspace_root: Path) -> str:
    """Validate a ``logs_reference`` value: relative, inside the workspace.

    Returns the POSIX-relative string unchanged when valid.
    """

    candidate = Path(relative_path)
    if candidate.is_absolute():
        raise RunnerProtocolError(
            "logs_reference must be relative to the execution workspace.",
            details={"logs_reference": relative_path},
        )
    try:
        resolve_within_root(workspace_root, relative_path)
    except Exception as exc:
        raise RunnerProtocolError(
            "logs_reference resolves outside the execution workspace.",
            details={"logs_reference": relative_path},
        ) from exc
    return candidate.as_posix()


# -- artifact metadata ------------------------------------------------------


def sha256_file(path: Path) -> str:
    """Streaming SHA-256 of a file, returned as plain lower-case hex."""

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_artifact(
    name: str,
    resolved_path: Path,
    *,
    workspace_root: Path,
    media_type: str = DEFAULT_MEDIA_TYPE,
) -> dict[str, object]:
    """Build the frozen five-key artifact dictionary for an existing file.

    ``relative_path`` is computed with
    :func:`~backend.app.dataset_manager.paths.relative_to_root`, which raises
    rather than leaking an absolute path outside the workspace.

    Raises:
        RunnerProtocolError: if the file is missing, is not a regular file, or
            lies outside the workspace.
    """

    if not resolved_path.is_file():
        raise RunnerProtocolError(
            "Declared artifact does not exist or is not a regular file.",
            details={"name": name},
        )
    try:
        relative = relative_to_root(resolved_path, workspace_root)
    except Exception as exc:
        raise RunnerProtocolError(
            "Artifact is not inside the execution workspace.",
            details={"name": name},
        ) from exc

    digest = sha256_file(resolved_path)
    if not _SHA256_HEX.match(digest):  # pragma: no cover - defensive
        raise RunnerProtocolError(
            "Computed artifact digest is not valid SHA-256 hex.",
            details={"name": name},
        )

    artifact = {
        "name": name,
        "relative_path": relative,
        "size_bytes": resolved_path.stat().st_size,
        "sha256": digest,
        "media_type": media_type,
    }
    if set(artifact) != ARTIFACT_KEYS:  # pragma: no cover - defensive
        raise RunnerProtocolError("Artifact dictionary keys are not the frozen set.")
    return artifact


__all__ = [
    "ARTIFACT_KEYS",
    "DEFAULT_MEDIA_TYPE",
    "assert_logs_reference",
    "assert_writable",
    "build_artifact",
    "resolve_artifact_path",
    "sha256_file",
    "validate_execution_id",
]
