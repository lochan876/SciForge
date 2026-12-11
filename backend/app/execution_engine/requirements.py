"""Provisional dataset requirement resolver (Phase B).

**This contract is provisional.** ``ExperimentSpec.dataset_requirements`` is typed
``list[dict[str, Any]]`` in the shared schema, so its internal shape is not
enforced anywhere. Division 1 owns that field and must confirm the key set before
this resolver can be treated as final.

Until then the resolver is deliberately **closed and defensive**: unknown keys are
rejected rather than ignored, so an extended contract fails loudly instead of
being silently misread.

Provisionally accepted keys::

    dataset_id          str   required
    role                str   optional ("primary" | "auxiliary")
    split               str   optional, recorded only -- never applied
    feature_columns     list  optional, expected feature names
    target_columns      list  optional, expected target names
    required_columns    list  optional, expected present columns
    constraints         dict  optional, recorded only -- never enforced
    notes               str   optional

Nothing here loads data, preprocesses, splits or trains. Constraints are recorded
and surfaced as ``constraint:not_enforced:<name>`` deviations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from backend.app.dataset_manager import DatasetManager
from backend.app.dataset_manager.errors import DatasetManagerError
from backend.app.execution_engine.errors import (
    DatasetNotRegisteredError,
    DatasetResolutionError,
    RequirementError,
)
from backend.app.execution_engine.vocabulary import DeviationCode

#: The closed, provisional key set for one requirement entry.
ALLOWED_REQUIREMENT_KEYS: frozenset[str] = frozenset(
    {
        "dataset_id",
        "role",
        "split",
        "feature_columns",
        "target_columns",
        "required_columns",
        "constraints",
        "notes",
    }
)

_ALLOWED_ROLES = frozenset({"primary", "auxiliary"})


@dataclass
class DatasetRequirement:
    """One parsed, still-unresolved dataset requirement."""

    dataset_id: str
    role: str = "primary"
    split: str | None = None
    feature_columns: list[str] = field(default_factory=list)
    target_columns: list[str] = field(default_factory=list)
    required_columns: list[str] = field(default_factory=list)
    constraints: dict[str, Any] = field(default_factory=dict)
    notes: str | None = None


def _as_str_list(value: object, *, field_name: str, dataset_id: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise RequirementError(
            f"'{field_name}' must be a list of column names.",
            details={"dataset_id": dataset_id, "field": field_name, "value": repr(value)},
        )
    names: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item:
            raise RequirementError(
                f"'{field_name}' must contain non-empty strings.",
                details={"dataset_id": dataset_id, "field": field_name, "value": repr(item)},
            )
        names.append(item)
    return names


def parse_requirement(entry: object) -> DatasetRequirement:
    """Parse one requirement entry.

    Raises:
        RequirementError: if the entry is not a mapping, lacks a usable
            ``dataset_id``, contains unknown keys, or has wrongly typed fields.
    """

    if not isinstance(entry, dict):
        raise RequirementError(
            "Each dataset requirement must be a mapping.",
            details={"value": repr(entry)},
        )

    unknown = sorted(set(entry) - ALLOWED_REQUIREMENT_KEYS)
    if unknown:
        # Fails loudly on purpose: the contract is provisional and must not be
        # silently extended or misread.
        raise RequirementError(
            "Dataset requirement contains unrecognised keys.",
            details={"unknown_keys": unknown, "allowed_keys": sorted(ALLOWED_REQUIREMENT_KEYS)},
        )

    dataset_id = entry.get("dataset_id")
    if not isinstance(dataset_id, str) or not dataset_id.strip():
        raise RequirementError(
            "Dataset requirement must declare a non-empty 'dataset_id'.",
            details={"value": repr(dataset_id)},
        )
    dataset_id = dataset_id.strip()

    role = entry.get("role", "primary")
    if not isinstance(role, str) or role not in _ALLOWED_ROLES:
        raise RequirementError(
            "'role' must be one of 'primary' or 'auxiliary'.",
            details={"dataset_id": dataset_id, "role": repr(role)},
        )

    split = entry.get("split")
    if split is not None and (not isinstance(split, str) or not split):
        raise RequirementError(
            "'split' must be a non-empty string when present.",
            details={"dataset_id": dataset_id, "split": repr(split)},
        )

    constraints = entry.get("constraints", {})
    if constraints is None:
        constraints = {}
    if not isinstance(constraints, dict):
        raise RequirementError(
            "'constraints' must be a mapping.",
            details={"dataset_id": dataset_id, "constraints": repr(constraints)},
        )

    notes = entry.get("notes")
    if notes is not None and not isinstance(notes, str):
        raise RequirementError(
            "'notes' must be a string when present.",
            details={"dataset_id": dataset_id},
        )

    return DatasetRequirement(
        dataset_id=dataset_id,
        role=role,
        split=split,
        feature_columns=_as_str_list(
            entry.get("feature_columns"), field_name="feature_columns", dataset_id=dataset_id
        ),
        target_columns=_as_str_list(
            entry.get("target_columns"), field_name="target_columns", dataset_id=dataset_id
        ),
        required_columns=_as_str_list(
            entry.get("required_columns"), field_name="required_columns", dataset_id=dataset_id
        ),
        constraints=dict(constraints),
        notes=notes,
    )


def parse_requirements(requirements: object) -> list[DatasetRequirement]:
    """Parse every requirement in an ``ExperimentSpec``.

    An empty requirement list is legal: a mock orchestration run needs no real
    dataset, and requiring one would be inventing a constraint.
    """

    if requirements is None:
        return []
    if isinstance(requirements, (str, bytes)) or not isinstance(requirements, (list, tuple)):
        raise RequirementError(
            "dataset_requirements must be a list of mappings.",
            details={"value": repr(requirements)},
        )
    return [parse_requirement(entry) for entry in requirements]


# -- resolution -------------------------------------------------------------


@dataclass
class ResolvedRequirementData:
    """Intermediate resolution result, consumed by the dataset gate."""

    requirement: DatasetRequirement
    definition: object
    inspection: object


@dataclass
class ResolutionNarration:
    """Deviations and constraints collected while resolving."""

    deviations: list[str] = field(default_factory=list)
    constraints: dict[str, dict[str, Any]] = field(default_factory=dict)


def check_requirement_columns(
    requirement: DatasetRequirement,
    *,
    present_columns: set[str],
    definition_features: list[str],
    definition_targets: list[str],
) -> list[str]:
    """Check a requirement's declared columns against the file and the definition.

    Two independent checks are performed:

    * the column must exist in the **file**;
    * the column must be declared with a compatible role in the **definition**
      (a requirement cannot conjure a target the registry never confirmed).

    Returns:
        A list of greppable deviation strings for non-fatal findings. A missing
        column is *not* a deviation -- it is fatal and raised by the caller.
    """

    deviations: list[str] = []

    def _assert_present(names: list[str], what: str) -> None:
        missing = [name for name in names if name not in present_columns]
        if missing:
            raise RequirementError(
                f"Requirement for '{requirement.dataset_id}' names {what} that are "
                "not present in the dataset file.",
                details={
                    "dataset_id": requirement.dataset_id,
                    "missing": missing,
                    "present": sorted(present_columns),
                },
            )

    _assert_present(requirement.required_columns, "required columns")
    _assert_present(requirement.feature_columns, "feature columns")
    _assert_present(requirement.target_columns, "target columns")

    # Requested roles that the registry has not confirmed are surfaced, not
    # silently accepted: the dataset is not training-ready just because a
    # requirement mentions a column.
    if requirement.feature_columns and not definition_features:
        deviations.append(
            f"{DeviationCode.ROLES_UNRESOLVED.value}:features:{requirement.dataset_id}"
        )
    if requirement.target_columns and not definition_targets:
        deviations.append(
            f"{DeviationCode.ROLES_UNRESOLVED.value}:targets:{requirement.dataset_id}"
        )
    return deviations


def resolve_requirement(
    requirement: DatasetRequirement,
    manager: DatasetManager,
    *,
    mode: str = "full",
) -> tuple[object, object]:
    """Resolve one requirement to ``(definition, inspection)``.

    Inspection always runs in ``FULL`` mode with fingerprinting, because sampled
    statistics are insufficient to authorise an execution and the fingerprint is
    the provenance anchor.

    Raises:
        DatasetNotRegisteredError: if the id is unknown to the registry.
        DatasetResolutionError: if the Dataset Manager cannot produce an artifact
            or an inspection.
    """

    try:
        definition = manager.get_definition(requirement.dataset_id)
    except DatasetManagerError as exc:
        raise DatasetNotRegisteredError(
            f"Dataset '{requirement.dataset_id}' is not registered.",
            details={
                "dataset_id": requirement.dataset_id,
                "cause": exc.error_code.value,
            },
        ) from exc

    try:
        inspection = manager.inspect(
            requirement.dataset_id, mode=mode, fingerprint=True
        )
    except DatasetManagerError as exc:
        raise DatasetResolutionError(
            f"Dataset '{requirement.dataset_id}' could not be inspected: {exc.message}",
            details={
                "dataset_id": requirement.dataset_id,
                "cause": exc.error_code.value,
                "cause_details": exc.details,
            },
        ) from exc

    return definition, inspection


__all__ = [
    "ALLOWED_REQUIREMENT_KEYS",
    "DatasetRequirement",
    "ResolutionNarration",
    "ResolvedRequirementData",
    "check_requirement_columns",
    "parse_requirement",
    "parse_requirements",
    "resolve_requirement",
]
