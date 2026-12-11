"""Minimal Dataset Manager façade.

The service is the only entry point other modules should use. In Phase A it
exposes registry lookup and bounded inspection, plus a projection onto the shared
``DatasetMetadata`` schema.

Projection rules (see module README):

* ``file_location`` identifies the *specific artifact* being described (raw file),
  always relative to the raw root. It never contains an absolute external path.
* ``preprocessing_status`` is a value from the closed internal vocabulary.
* ``source`` carries a source URL only. The provider name is never substituted for
  it; when no URL is known the field is ``None`` and a warning is reported.
* Empty ``feature_columns``/``target_columns`` mean **unresolved**, never
  "verified empty". Each list is projected independently from its own declared
  roles, so a confirmed target survives even when feature roles are unresolved.
* ``sample_count`` is populated only from an **exact** row count. Sampled or
  estimated counts are never written into the shared schema.
* Definition-level warnings (licence, source URL, pending verification) are merged
  into every inspection result, so a consumer of ``inspect()`` never needs to
  query the registry separately.
"""

from __future__ import annotations

from pathlib import Path

from backend.app.dataset_manager.errors import (
    DatasetFileNotFoundError,
    LayoutAmbiguousError,
    UnsupportedFormatError,
    ValidationIssue,
)
from backend.app.dataset_manager.fingerprint import file_fingerprint
from backend.app.dataset_manager.inspect import (
    DatasetInspector,
    InspectionResult,
    normalise_inspection_mode,
)
from backend.app.dataset_manager.paths import (
    glob_within_root,
    relative_to_root,
    resolve_dataset_directory,
    resolve_within_root,
    validate_dataset_id,
)
from backend.app.dataset_manager.registry.loader import check_definition
from backend.app.dataset_manager.registry.models import DatasetDefinition
from backend.app.dataset_manager.registry.registry import DatasetRegistry
from backend.app.dataset_manager.settings import DatasetManagerSettings
from backend.app.dataset_manager.vocabulary import InspectionMode, RowCountStatus
from backend.app.schemas.dataset import DatasetMetadata


class DatasetManager:
    """Facade over the registry and the inspector."""

    def __init__(
        self,
        registry: DatasetRegistry,
        settings: DatasetManagerSettings | None = None,
        inspector: DatasetInspector | None = None,
    ) -> None:
        self._registry = registry
        self._settings = settings or DatasetManagerSettings()
        self._inspector = inspector or DatasetInspector(self._settings)

    # -- construction -------------------------------------------------------

    @classmethod
    def from_definitions_directory(
        cls,
        definitions_root: Path | str,
        settings: DatasetManagerSettings | None = None,
    ) -> "DatasetManager":
        """Build a manager from a definitions directory."""

        registry = DatasetRegistry.from_directory(definitions_root)
        return cls(registry, settings)

    # -- registry -----------------------------------------------------------

    @property
    def registry(self) -> DatasetRegistry:
        return self._registry

    @property
    def settings(self) -> DatasetManagerSettings:
        return self._settings

    def list_datasets(self, domain: str | None = None) -> list[DatasetDefinition]:
        """List definitions, optionally filtered by domain.

        Raises:
            UnsupportedDomainError: if ``domain`` is not in the closed vocabulary.
        """

        if domain is None:
            return self._registry.all()
        return self._registry.by_domain(domain)

    def get_definition(self, dataset_id: str) -> DatasetDefinition:
        """Return a definition or raise ``DatasetNotFoundError``."""

        validate_dataset_id(dataset_id)
        return self._registry.get(dataset_id)

    # -- inspection ---------------------------------------------------------

    def inspect(
        self,
        dataset_id: str,
        *,
        mode: InspectionMode | str = InspectionMode.SAMPLED,
        fingerprint: bool = False,
        relative_path: str | None = None,
    ) -> InspectionResult:
        """Inspect a dataset artifact inside the raw-data root.

        Args:
            dataset_id: Registered dataset id.
            mode: ``"sampled"`` (bounded) or ``"full"`` (exact statistics too).
                Accepts an :class:`InspectionMode` member or its string value.
            fingerprint: Whether to compute the streaming SHA-256 of the file.
            relative_path: Optional path relative to the dataset directory.

        Raises:
            ValueError: if ``mode`` is not a supported inspection mode.
            DatasetNotFoundError: if the dataset is not registered.
            UnsupportedFormatError: if the dataset format has no adapter.
            DatasetFileNotFoundError: if no file matches the layout.
            LayoutAmbiguousError: if a glob layout matches several files.
            PathTraversalError: if any path escapes the raw root.
        """

        mode_value = normalise_inspection_mode(mode)

        definition = self.get_definition(dataset_id)
        if not definition.format_supported:
            raise UnsupportedFormatError(
                f"Dataset '{dataset_id}' declares format "
                f"'{definition.format.value}', which has no adapter in this phase.",
                details={"dataset_id": dataset_id, "format": definition.format.value},
            )

        artifact = self.resolve_artifact(dataset_id, relative_path=relative_path)
        file_location = relative_to_root(artifact, self._settings.raw_root)

        result = self._inspector.inspect(
            definition,
            artifact,
            file_location=file_location,
            mode=mode_value,
            fingerprint=fingerprint,
        )
        return result.model_copy(
            update={"issues": merge_issues(check_definition(definition), result.issues)}
        )

    def inspect_and_project(
        self,
        dataset_id: str,
        *,
        mode: InspectionMode | str = InspectionMode.SAMPLED,
        fingerprint: bool = True,
    ) -> tuple[InspectionResult, DatasetMetadata]:
        """Inspect a dataset and project the result onto ``DatasetMetadata``."""

        result = self.inspect(dataset_id, mode=mode, fingerprint=fingerprint)
        definition = self.get_definition(dataset_id)
        return result, self.to_metadata(definition, result)

    def resolve_artifact(
        self,
        dataset_id: str,
        *,
        relative_path: str | None = None,
    ) -> Path:
        """Resolve the raw artifact path for a dataset.

        The dataset directory is resolved and checked against the raw root before
        any glob or file access, so a symlinked dataset directory that escapes the
        root is rejected.

        Raises:
            DatasetRootEscapeError: if the dataset directory escapes the raw root.
            DatasetFileNotFoundError: if no file matches, or a glob matches none.
            LayoutAmbiguousError: if a glob layout matches several files.
        """

        definition = self.get_definition(dataset_id)
        dataset_dir = resolve_dataset_directory(
            self._settings.raw_root, definition.dataset_id
        )

        if relative_path is not None:
            candidate = resolve_within_root(dataset_dir, relative_path)
            if not candidate.is_file():
                raise DatasetFileNotFoundError(
                    "Dataset file not found.",
                    details={"dataset_id": dataset_id, "path": str(candidate)},
                )
            return candidate

        matches = glob_within_root(dataset_dir, definition.layout.pattern)
        files = [match for match in matches if match.is_file()]
        if not files:
            raise DatasetFileNotFoundError(
                "No dataset file matches the declared layout pattern. "
                "Place the dataset under data/raw/<dataset_id>/ before inspection.",
                details={
                    "dataset_id": dataset_id,
                    "dataset_root": str(dataset_dir),
                    "pattern": definition.layout.pattern,
                },
            )
        if len(files) > 1:
            raise LayoutAmbiguousError(
                "The declared layout matched several files; Phase A inspects a single "
                "artifact. Pass relative_path explicitly.",
                details={
                    "dataset_id": dataset_id,
                    "pattern": definition.layout.pattern,
                    "matches": [path.name for path in files],
                },
            )
        return files[0]

    # -- shared-schema projection -------------------------------------------

    def to_metadata(
        self,
        definition: DatasetDefinition,
        inspection: InspectionResult | None = None,
    ) -> DatasetMetadata:
        """Project a definition (and optional inspection) onto ``DatasetMetadata``.

        Unresolved roles produce empty lists. ``sample_count`` is filled only when
        the row count is exact.
        """

        sample_count = None
        file_location = None
        fingerprint = None

        if inspection is not None:
            if inspection.row_count_status is RowCountStatus.EXACT:
                sample_count = inspection.row_count
            file_location = inspection.file_location
            fingerprint = inspection.fingerprint

        return DatasetMetadata(
            dataset_id=definition.dataset_id,
            name=definition.display_name,
            # A URL only. The provider name is deliberately not substituted.
            source=definition.source.url,
            version=definition.source.acquired_version,
            format=definition.format.value,
            task_type=definition.task_types[0] if definition.task_types else None,
            # Projected independently: an empty list means "unresolved" for that
            # list, never "verified empty".
            feature_columns=list(definition.feature_columns),
            target_columns=list(definition.target_columns),
            sample_count=sample_count,
            file_location=file_location,
            fingerprint=fingerprint,
            preprocessing_status=(
                inspection.preprocessing_status.value
                if inspection is not None
                else "raw"
            ),
        )

    def fingerprint_artifact(self, dataset_id: str) -> str:
        """Return the streaming SHA-256 fingerprint of a dataset artifact."""

        return file_fingerprint(self.resolve_artifact(dataset_id))


def merge_issues(
    primary: list[ValidationIssue],
    secondary: list[ValidationIssue],
) -> list[ValidationIssue]:
    """Merge issue lists without duplicates.

    Two issues are duplicates when they share a code, severity, field and column.
    The message is deliberately excluded: the definition check and the inspection
    describe the same finding with different wording, and reporting it twice adds
    noise without information. Definition-level issues come first so provenance
    warnings lead.
    """

    merged: list[ValidationIssue] = []
    seen: set[tuple[object, ...]] = set()
    for issue in [*primary, *secondary]:
        key = (issue.code, issue.severity, issue.field, issue.column)
        if key in seen:
            continue
        seen.add(key)
        merged.append(issue)
    return merged


__all__ = ["DatasetManager", "merge_issues"]
