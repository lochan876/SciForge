"""SciForge Dataset Manager (Division 2).

Phase A scope: registry lookup, safe path handling and bounded dataset inspection.

The public surface is deliberately small. Import ``DatasetManager`` for routine
use; import the typed errors when you need to handle failures, and the vocabulary
enums when you need to interpret reported states. Inspection result models live in
:mod:`backend.app.dataset_manager.inspect` and are not re-exported here.
"""

from backend.app.dataset_manager.errors import (
    DatasetEncodingError,
    DatasetFileNotFoundError,
    DatasetManagerError,
    DatasetNotFoundError,
    DatasetParsingError,
    DatasetRootEscapeError,
    DefinitionInvalidError,
    DefinitionsDirectoryNotFoundError,
    DuplicateDatasetIdError,
    EmptyDatasetError,
    InvalidDatasetIdError,
    LayoutAmbiguousError,
    PathTraversalError,
    RawDataWriteBlockedError,
    SettingsInvalidError,
    UnsupportedDomainError,
    UnsupportedFormatError,
    ValidationIssue,
)
from backend.app.dataset_manager.registry.models import DatasetDefinition
from backend.app.dataset_manager.registry.registry import DatasetRegistry
from backend.app.dataset_manager.service import DatasetManager
from backend.app.dataset_manager.settings import DatasetManagerSettings
from backend.app.dataset_manager.vocabulary import (
    ColumnRole,
    DatasetDomain,
    DatasetFormat,
    DelimiterStyle,
    DuplicateDetectionStatus,
    InspectionMode,
    PreprocessingStatus,
    RoleResolutionStatus,
    RowCountStatus,
    StatisticsStatus,
    VerificationStatus,
)

__all__ = [
    # entry points
    "DatasetManager",
    "DatasetManagerSettings",
    "DatasetRegistry",
    "DatasetDefinition",
    # errors
    "DatasetManagerError",
    "DatasetNotFoundError",
    "InvalidDatasetIdError",
    "DefinitionInvalidError",
    "DefinitionsDirectoryNotFoundError",
    "DuplicateDatasetIdError",
    "PathTraversalError",
    "DatasetRootEscapeError",
    "RawDataWriteBlockedError",
    "DatasetFileNotFoundError",
    "UnsupportedFormatError",
    "LayoutAmbiguousError",
    "DatasetParsingError",
    "EmptyDatasetError",
    "DatasetEncodingError",
    "SettingsInvalidError",
    "UnsupportedDomainError",
    "ValidationIssue",
    # vocabulary
    "DatasetFormat",
    "DelimiterStyle",
    "PreprocessingStatus",
    "RoleResolutionStatus",
    "ColumnRole",
    "DatasetDomain",
    "InspectionMode",
    "RowCountStatus",
    "StatisticsStatus",
    "DuplicateDetectionStatus",
    "VerificationStatus",
]
