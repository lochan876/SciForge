"""In-memory registry of dataset definitions.

The registry is a read-only index over validated ``DatasetDefinition`` objects. It
performs no file I/O on datasets and never writes anything, so it is safe to build
once at application start-up.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from backend.app.dataset_manager.errors import (
    DatasetNotFoundError,
    UnsupportedDomainError,
    ValidationIssue,
    issues_have_errors,
)
from backend.app.dataset_manager.registry.loader import (
    check_definition,
    load_definitions,
)
from backend.app.dataset_manager.registry.models import DatasetDefinition
from backend.app.dataset_manager.vocabulary import DatasetDomain


class DatasetRegistry:
    """Lookup index over validated dataset definitions."""

    def __init__(self, definitions: list[DatasetDefinition]) -> None:
        self._definitions: dict[str, DatasetDefinition] = {}
        self._by_domain: dict[DatasetDomain, list[str]] = defaultdict(list)

        for definition in definitions:
            self._definitions[definition.dataset_id] = definition
            self._by_domain[definition.domain].append(definition.dataset_id)

        for dataset_ids in self._by_domain.values():
            dataset_ids.sort()

    # -- construction -------------------------------------------------------

    @classmethod
    def from_directory(cls, definitions_root: Path | str) -> "DatasetRegistry":
        """Build a registry from a definitions directory.

        Raises:
            DefinitionsDirectoryNotFoundError: if the directory is absent.
            DefinitionInvalidError: if any definition is invalid.
            DuplicateDatasetIdError: if ids collide.
        """

        return cls(load_definitions(definitions_root))

    # -- lookup -------------------------------------------------------------

    def get(self, dataset_id: str) -> DatasetDefinition:
        """Return a definition or raise ``DatasetNotFoundError``."""

        try:
            return self._definitions[dataset_id]
        except KeyError as exc:
            raise DatasetNotFoundError(
                f"Dataset '{dataset_id}' is not registered.",
                details={"dataset_id": dataset_id, "available": self.dataset_ids()},
            ) from exc

    def get_or_none(self, dataset_id: str) -> DatasetDefinition | None:
        """Return a definition or ``None``."""

        return self._definitions.get(dataset_id)

    def contains(self, dataset_id: str) -> bool:
        return dataset_id in self._definitions

    def all(self) -> list[DatasetDefinition]:
        """All definitions, sorted by dataset id."""

        return [self._definitions[key] for key in self.dataset_ids()]

    def dataset_ids(self) -> list[str]:
        return sorted(self._definitions)

    def by_domain(self, domain: DatasetDomain | str) -> list[DatasetDefinition]:
        """Definitions for one domain.

        Args:
            domain: A :class:`DatasetDomain` member or its string value.

        Raises:
            UnsupportedDomainError: if the domain is not in the closed vocabulary.
        """

        domain_value = self._coerce_domain(domain)
        return [self._definitions[key] for key in self._by_domain.get(domain_value, [])]

    def parse_domain(self, domain: str) -> DatasetDomain:
        """Convert a raw string to a domain, raising on unknown values."""

        return self._coerce_domain(domain)

    def __len__(self) -> int:
        return len(self._definitions)

    def __contains__(self, dataset_id: object) -> bool:
        return isinstance(dataset_id, str) and dataset_id in self._definitions

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"DatasetRegistry({len(self._definitions)} datasets)"

    # -- reporting ----------------------------------------------------------

    def check_all(self) -> dict[str, list[ValidationIssue]]:
        """Return verification issues per dataset id.

        The mapping contains only datasets that produced at least one issue. An
        issue with severity ``error`` would mean a definition should not be used;
        Phase A definitions are expected to produce warnings only.
        """

        report: dict[str, list[ValidationIssue]] = {}
        for definition in self.all():
            issues = check_definition(definition)
            if issues:
                report[definition.dataset_id] = issues
        return report

    def is_usable(self, dataset_id: str) -> bool:
        """Whether a definition may be loaded in this phase.

        Usable means: the format has an adapter and the verification issues contain
        no errors. Warnings (e.g. unverified licence) do not make a dataset
        unusable, but they are reported to the caller.
        """

        definition = self.get(dataset_id)
        if not definition.format_supported:
            return False
        return not issues_have_errors(check_definition(definition))

    # -- internals ----------------------------------------------------------

    @staticmethod
    def _coerce_domain(domain: DatasetDomain | str) -> DatasetDomain:
        if isinstance(domain, DatasetDomain):
            return domain
        try:
            return DatasetDomain(domain)
        except ValueError as exc:
            raise UnsupportedDomainError(
                f"Unknown research domain '{domain}'.",
                details={"supported": [member.value for member in DatasetDomain]},
            ) from exc


__all__ = ["DatasetRegistry"]
