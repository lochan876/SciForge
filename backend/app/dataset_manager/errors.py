"""Exception hierarchy and validation-report vocabulary for the Dataset Manager.

Two distinct mechanisms are used deliberately:

* **Exceptions** (``DatasetManagerError`` and subclasses) are raised only when an
  operation cannot proceed at all, e.g. a path escapes its root, a dataset id is
  unknown, or a required file is absent.
* **Validation issues** (``ValidationIssue``) describe non-fatal findings such as
  an unverified licence, a missing declared column or observed missing values.
  They are accumulated into reports so that every observation stays traceable
  instead of aborting at the first problem.

Error codes and issue codes are closed vocabularies (``str`` enums) so that the
API layer can map them without importing module internals.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict

from backend.app.schemas.common import APIError


class ErrorCode(str, Enum):
    """Machine-readable identifiers for Dataset Manager exceptions."""

    DATASET_MANAGER_ERROR = "DATASET_MANAGER_ERROR"
    DATASET_NOT_FOUND = "DATASET_NOT_FOUND"
    INVALID_DATASET_ID = "INVALID_DATASET_ID"
    DEFINITION_INVALID = "DEFINITION_INVALID"
    DUPLICATE_DATASET_ID = "DUPLICATE_DATASET_ID"
    DEFINITIONS_DIR_NOT_FOUND = "DEFINITIONS_DIR_NOT_FOUND"
    PATH_TRAVERSAL_BLOCKED = "PATH_TRAVERSAL_BLOCKED"
    RAW_DATA_WRITE_BLOCKED = "RAW_DATA_WRITE_BLOCKED"
    DATASET_FILE_NOT_FOUND = "DATASET_FILE_NOT_FOUND"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    DATASET_PARSE_ERROR = "DATASET_PARSE_ERROR"
    EMPTY_DATASET = "EMPTY_DATASET"
    DATASET_ENCODING_ERROR = "DATASET_ENCODING_ERROR"
    SETTINGS_INVALID = "SETTINGS_INVALID"
    UNSUPPORTED_DOMAIN = "UNSUPPORTED_DOMAIN"
    LAYOUT_AMBIGUOUS = "LAYOUT_AMBIGUOUS"
    DATASET_ROOT_ESCAPE = "DATASET_ROOT_ESCAPE"


class IssueSeverity(str, Enum):
    """Severity of a reported validation issue."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class IssueCode(str, Enum):
    """Closed vocabulary of reported issues.

    Definition-level codes are produced while loading registry entries; data-level
    codes are produced while inspecting a dataset file.
    """

    # Definition-level
    LICENCE_UNVERIFIED = "LICENCE_UNVERIFIED"
    VERIFICATION_PENDING = "VERIFICATION_PENDING"
    CHECKSUM_MISSING = "CHECKSUM_MISSING"
    SOURCE_URL_MISSING = "SOURCE_URL_MISSING"
    FORMAT_NOT_IMPLEMENTED = "FORMAT_NOT_IMPLEMENTED"

    # Data-level
    TIME_COLUMN_MISSING = "TIME_COLUMN_MISSING"
    TIME_PARSE_FAILED = "TIME_PARSE_FAILED"
    CHRONOLOGY_ORDER_VIOLATION = "CHRONOLOGY_ORDER_VIOLATION"
    REQUIRED_COLUMN_MISSING = "REQUIRED_COLUMN_MISSING"
    DECLARED_COLUMN_MISSING = "DECLARED_COLUMN_MISSING"
    UNDECLARED_COLUMNS = "UNDECLARED_COLUMNS"
    DECLARED_DTYPE_MISMATCH = "DECLARED_DTYPE_MISMATCH"
    MISSING_VALUES_PRESENT = "MISSING_VALUES_PRESENT"
    ROLES_UNRESOLVED = "ROLES_UNRESOLVED"
    SAMPLE_LIMITED = "SAMPLE_LIMITED"
    WINDOWED_DUPLICATE_DETECTION = "WINDOWED_DUPLICATE_DETECTION"


class ValidationIssue(BaseModel):
    """A single non-fatal observation produced while loading or inspecting."""

    model_config = ConfigDict(extra="forbid")

    code: IssueCode
    severity: IssueSeverity
    message: str
    field: str | None = None
    column: str | None = None
    details: dict[str, Any] | None = None


def issues_have_errors(issues: list[ValidationIssue]) -> bool:
    """Return ``True`` when at least one issue has ``severity == error``."""

    return any(issue.severity is IssueSeverity.ERROR for issue in issues)


class DatasetManagerError(Exception):
    """Base class for all Dataset Manager exceptions."""

    error_code: ErrorCode = ErrorCode.DATASET_MANAGER_ERROR

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = dict(details or {})

    def to_api_error(self) -> APIError:
        """Project this exception onto the shared ``APIError`` schema."""

        return APIError(
            error_code=self.error_code.value,
            message=self.message,
            details=self.details or None,
            request_id=None,
        )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"{type(self).__name__}({self.message!r})"


class DatasetNotFoundError(DatasetManagerError):
    """Raised when a dataset id is not present in the registry."""

    error_code = ErrorCode.DATASET_NOT_FOUND


class InvalidDatasetIdError(DatasetManagerError, ValueError):
    """Raised when a dataset id does not satisfy the accepted format."""

    error_code = ErrorCode.INVALID_DATASET_ID


class DefinitionInvalidError(DatasetManagerError):
    """Raised when a registry definition cannot be parsed or validated."""

    error_code = ErrorCode.DEFINITION_INVALID


class DuplicateDatasetIdError(DatasetManagerError):
    """Raised when two definitions declare the same dataset id."""

    error_code = ErrorCode.DUPLICATE_DATASET_ID


class DefinitionsDirectoryNotFoundError(DatasetManagerError):
    """Raised when the registry definitions directory does not exist."""

    error_code = ErrorCode.DEFINITIONS_DIR_NOT_FOUND


class PathTraversalError(DatasetManagerError, ValueError):
    """Raised when a path escapes its permitted root after resolution."""

    error_code = ErrorCode.PATH_TRAVERSAL_BLOCKED


class RawDataWriteBlockedError(DatasetManagerError, PermissionError):
    """Raised on any Dataset Manager attempt to write inside a raw-data root.

    This is an application-level guard. It does not make raw files physically
    unwritable for other processes.
    """

    error_code = ErrorCode.RAW_DATA_WRITE_BLOCKED


class DatasetFileNotFoundError(DatasetManagerError):
    """Raised when the expected dataset file is absent from the raw-data root."""

    error_code = ErrorCode.DATASET_FILE_NOT_FOUND


class UnsupportedFormatError(DatasetManagerError):
    """Raised when a declared dataset format has no adapter in this phase."""

    error_code = ErrorCode.UNSUPPORTED_FORMAT


class DatasetParsingError(DatasetManagerError):
    """Raised when a dataset file cannot be parsed with the configured options."""

    error_code = ErrorCode.DATASET_PARSE_ERROR


class EmptyDatasetError(DatasetParsingError):
    """Raised when a dataset file contains no parseable content at all."""

    error_code = ErrorCode.EMPTY_DATASET


class DatasetEncodingError(DatasetParsingError):
    """Raised when a dataset file cannot be decoded with the configured encoding."""

    error_code = ErrorCode.DATASET_ENCODING_ERROR


class LayoutAmbiguousError(DatasetManagerError):
    """Raised when a layout matches several files and none was selected."""

    error_code = ErrorCode.LAYOUT_AMBIGUOUS


class DatasetRootEscapeError(PathTraversalError):
    """Raised when a dataset directory resolves outside the raw-data root."""

    error_code = ErrorCode.DATASET_ROOT_ESCAPE


class UnsupportedDomainError(DatasetManagerError, ValueError):
    """Raised when a research domain is not part of the closed vocabulary."""

    error_code = ErrorCode.UNSUPPORTED_DOMAIN


class SettingsInvalidError(DatasetManagerError):
    """Raised when Dataset Manager settings are internally inconsistent."""

    error_code = ErrorCode.SETTINGS_INVALID


__all__ = [
    "DatasetEncodingError",
    "DatasetFileNotFoundError",
    "DatasetManagerError",
    "DatasetNotFoundError",
    "DatasetParsingError",
    "DefinitionInvalidError",
    "DefinitionsDirectoryNotFoundError",
    "DuplicateDatasetIdError",
    "EmptyDatasetError",
    "ErrorCode",
    "DatasetRootEscapeError",
    "InvalidDatasetIdError",
    "IssueCode",
    "IssueSeverity",
    "LayoutAmbiguousError",
    "PathTraversalError",
    "RawDataWriteBlockedError",
    "SettingsInvalidError",
    "UnsupportedDomainError",
    "UnsupportedFormatError",
    "ValidationIssue",
    "issues_have_errors",
]
