"""Loading and checking of YAML dataset registry definitions.

Loading is strict about structure (unknown keys are rejected by the models) and
lenient about *verification state*: an unverified licence or a pending column list
produces a warning, never an exception. That distinction matters because a
definition describing a dataset nobody has downloaded yet is legitimate, while a
definition with an unknown key or a traversal path is a bug.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import yaml
from pydantic import ValidationError

from backend.app.dataset_manager.errors import (
    DefinitionInvalidError,
    DefinitionsDirectoryNotFoundError,
    DuplicateDatasetIdError,
    IssueCode,
    IssueSeverity,
    ValidationIssue,
)
from backend.app.dataset_manager.registry.models import DatasetDefinition

#: File suffixes recognised as registry definitions.
DEFINITION_SUFFIXES = (".yaml", ".yml")


def load_definition_file(path: Path | str) -> DatasetDefinition:
    """Load and validate a single definition file.

    Args:
        path: Path to a YAML definition file.

    Raises:
        DefinitionInvalidError: if the file is unreadable, is not a YAML mapping,
            fails model validation, or declares a mismatched ``dataset_id``/filename.
    """

    definition_path = Path(path)
    try:
        raw_text = definition_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DefinitionInvalidError(
            f"Unable to read definition file: {exc}",
            details={"path": str(definition_path)},
        ) from exc

    try:
        payload = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise DefinitionInvalidError(
            f"Definition file is not valid YAML: {exc}",
            details={"path": str(definition_path)},
        ) from exc

    if not isinstance(payload, dict):
        raise DefinitionInvalidError(
            "Definition file must contain a YAML mapping at the top level.",
            details={"path": str(definition_path), "found": type(payload).__name__},
        )

    try:
        definition = DatasetDefinition.model_validate(payload)
    except ValidationError as exc:
        raise DefinitionInvalidError(
            f"Definition file failed validation: {definition_path.name}",
            details={
                "path": str(definition_path),
                "errors": [
                    {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
                    for error in exc.errors()
                ],
            },
        ) from exc

    if definition_path.stem != definition.dataset_id:
        # The filename must match the dataset id so the registry stays reviewable.
        raise DefinitionInvalidError(
            "Definition filename must match the dataset_id.",
            details={
                "path": str(definition_path),
                "filename_stem": definition_path.stem,
                "dataset_id": definition.dataset_id,
            },
        )

    return definition


def load_definitions(definitions_root: Path | str) -> list[DatasetDefinition]:
    """Load every definition under ``definitions_root`` (recursively).

    Raises:
        DefinitionsDirectoryNotFoundError: if the root does not exist.
        DefinitionInvalidError: if any definition fails to load.
        DuplicateDatasetIdError: if two definitions declare the same id.
    """

    root = Path(definitions_root)
    if not root.is_dir():
        raise DefinitionsDirectoryNotFoundError(
            "Registry definitions directory does not exist.",
            details={"definitions_root": str(root)},
        )

    paths = sorted(
        path
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in DEFINITION_SUFFIXES
    )

    definitions = [load_definition_file(path) for path in paths]

    by_id: dict[str, list[str]] = defaultdict(list)
    for path, definition in zip(paths, definitions):
        by_id[definition.dataset_id].append(str(path))

    duplicates = {key: value for key, value in by_id.items() if len(value) > 1}
    if duplicates:
        raise DuplicateDatasetIdError(
            "Duplicate dataset_id values found across definition files.",
            details={"duplicates": duplicates},
        )

    return definitions


def check_definition(definition: DatasetDefinition) -> list[ValidationIssue]:
    """Return non-fatal issues about a definition's verification state.

    These issues do not prevent registration; they make unverified metadata
    explicit so that callers never treat it as confirmed.
    """

    issues: list[ValidationIssue] = []

    if not definition.source.licence_known:
        issues.append(
            ValidationIssue(
                code=IssueCode.LICENCE_UNVERIFIED,
                severity=IssueSeverity.WARNING,
                message=(
                    f"Dataset '{definition.dataset_id}' has no confirmed licence. "
                    "Distribute and cite it only after the licence is verified."
                ),
                field="source.licence",
            )
        )

    if definition.source.url is None:
        issues.append(
            ValidationIssue(
                code=IssueCode.SOURCE_URL_MISSING,
                severity=IssueSeverity.WARNING,
                message=f"Dataset '{definition.dataset_id}' has no source URL.",
                field="source.url",
            )
        )

    if definition.source.expected_sha256 is None:
        issues.append(
            ValidationIssue(
                code=IssueCode.CHECKSUM_MISSING,
                severity=IssueSeverity.INFO,
                message=(
                    f"Dataset '{definition.dataset_id}' has no pinned checksum; "
                    "file integrity cannot be verified against a known value."
                ),
                field="source.expected_sha256",
            )
        )

    pending = definition.pending_verification_fields
    if pending:
        issues.append(
            ValidationIssue(
                code=IssueCode.VERIFICATION_PENDING,
                severity=IssueSeverity.WARNING,
                message=(
                    f"Dataset '{definition.dataset_id}' has fields pending "
                    f"verification: {pending}."
                ),
                field="verification",
                details={"pending_fields": pending},
            )
        )

    if not definition.format_supported:
        issues.append(
            ValidationIssue(
                code=IssueCode.FORMAT_NOT_IMPLEMENTED,
                severity=IssueSeverity.WARNING,
                message=(
                    f"Dataset '{definition.dataset_id}' declares format "
                    f"'{definition.format.value}', which has no adapter in this phase."
                ),
                field="format",
                details={"format": definition.format.value},
            )
        )

    if definition.role_resolution_status.value == "unresolved":
        issues.append(
            ValidationIssue(
                code=IssueCode.ROLES_UNRESOLVED,
                severity=IssueSeverity.INFO,
                message=(
                    f"Dataset '{definition.dataset_id}' does not confirm both feature "
                    "and target roles; DatasetMetadata projections will use empty "
                    "lists meaning 'unresolved'."
                ),
                field="columns",
            )
        )

    return issues


__all__ = [
    "DEFINITION_SUFFIXES",
    "check_definition",
    "load_definition_file",
    "load_definitions",
]
