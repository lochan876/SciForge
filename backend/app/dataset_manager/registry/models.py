"""Validated internal models for dataset registry definitions.

A *definition* declares everything the Dataset Manager may rely on for a dataset:
where the file is expected, how it is parsed, which columns exist, and what their
roles are. Definitions are versioned through ``model_version``.

Two rules shape these models:

* Nothing is assumed. Columns, roles, delimiters, time formats and licences are
  either declared or explicitly absent. There is no inference at load time.
* Unverified metadata does not fail validation. It is marked ``pending`` in the
  ``verification`` map and surfaces as a warning when the definition is checked.
"""

from __future__ import annotations

from enum import Enum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.dataset_manager.errors import InvalidDatasetIdError
from backend.app.dataset_manager.paths import validate_dataset_id
from backend.app.dataset_manager.vocabulary import (
    ChronologyOrder,
    ColumnRole,
    DatasetDomain,
    DatasetFormat,
    DelimiterStyle,
    RoleResolutionStatus,
    VerificationStatus,
)

#: Fields whose verification state must be tracked for every definition.
#: Any field not listed as ``verified`` is treated as pending.
TRACKED_VERIFICATION_FIELDS: tuple[str, ...] = (
    "source.provider",
    "source.url",
    "source.licence",
    "source.acquired_version",
    "layout",
    "format",
    "parsing",
    "columns",
    "time",
)


class AcquisitionMode(str, Enum):
    """How the raw files are expected to reach ``data/raw/<dataset_id>/``.

    Phase A never downloads data; this is declarative provenance only.
    """

    MANUAL = "manual"
    DOWNLOAD = "download"
    API = "api"


class DatasetSource(BaseModel):
    """Provenance and licence information for a dataset."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str = Field(min_length=1)
    url: str | None = None
    licence: str | None = None
    licence_url: str | None = None
    citation: str | None = None
    acquisition: AcquisitionMode = AcquisitionMode.MANUAL
    acquired_version: str | None = None
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @property
    def licence_known(self) -> bool:
        """Whether a licence string is present at all."""

        return bool(self.licence and self.licence.strip())


class FileLayout(BaseModel):
    """Relative location of the dataset file under the dataset directory.

    A layout is a glob pattern evaluated inside the dataset directory. Phase A
    inspects exactly one artifact, so a pattern matching several files is reported
    as ambiguous rather than silently picking one.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pattern: str = Field(min_length=1)

    @field_validator("pattern")
    @classmethod
    def _validate_pattern(cls, value: str) -> str:
        if value.startswith(("/", "\\")):
            raise ValueError("layout.pattern must be relative to the dataset directory.")
        parts = value.replace("\\", "/").split("/")
        if ".." in parts:
            raise ValueError("layout.pattern must not contain '..' segments.")
        return value


class ParsingSpec(BaseModel):
    """Explicit parsing configuration for delimited text files.

    ``delimiter=None`` means the file format does not use a delimiter (e.g. a
    future JSON adapter) or that the delimiter is genuinely unknown. In the latter
    case the delimited adapter sniffs and reports what it detected, so the guess is
    never silent.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    delimiter: DelimiterStyle | None = None
    encoding: str = "utf-8"
    has_header: bool = True
    comment_prefix: str | None = None
    decimal_separator: str = "."
    quote_char: str = '"'
    skip_blank_lines: bool = True
    missing_tokens: list[str] = Field(default_factory=lambda: ["", "NA", "NaN", "null"])

    @field_validator("delimiter", mode="before")
    @classmethod
    def _resolve_delimiter(
        cls, value: DelimiterStyle | str | None
    ) -> DelimiterStyle | None:
        if value is None or isinstance(value, DelimiterStyle):
            return value
        return DelimiterStyle.from_token(str(value))

    @field_validator("encoding")
    @classmethod
    def _validate_encoding(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("parsing.encoding must be a non-empty codec name.")
        return value.strip()

    @field_validator("decimal_separator")
    @classmethod
    def _validate_decimal(cls, value: str) -> str:
        if value not in {".", ","}:
            raise ValueError("parsing.decimal_separator must be '.' or ','.")
        return value

    @field_validator("quote_char")
    @classmethod
    def _validate_quote_char(cls, value: str) -> str:
        if len(value) != 1:
            raise ValueError("parsing.quote_char must be exactly one character.")
        return value

    @field_validator("comment_prefix")
    @classmethod
    def _validate_comment_prefix(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value or len(value) > 4 or value.strip() != value:
            raise ValueError(
                "parsing.comment_prefix must be 1-4 non-whitespace characters."
            )
        return value

    @field_validator("missing_tokens")
    @classmethod
    def _validate_missing_tokens(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("parsing.missing_tokens must not contain duplicates.")
        return value


class TimeSpec(BaseModel):
    """Declared time-column semantics.

    ``timezone`` and ``format`` are recorded, never guessed, and timezone
    conversion is never performed implicitly.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    column: str = Field(min_length=1)
    format: str | None = None
    timezone: str | None = None
    frequency: str | None = None
    ordering: ChronologyOrder = ChronologyOrder.UNSPECIFIED

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str | None) -> str | None:
        """Validate IANA timezone identifiers.

        Timezones are recorded, never applied: validation here only prevents typos
        from being carried into provenance records.
        """

        if value is None:
            return None
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(
                f"time.timezone '{value}' is not a known IANA timezone identifier."
            ) from exc
        return value


class ColumnSpec(BaseModel):
    """A declared column and the role assigned to it by the definition."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    role: ColumnRole = ColumnRole.UNRESOLVED
    dtype: str | None = None
    unit: str | None = None
    required: bool = False
    description: str | None = None


class DatasetDefinition(BaseModel):
    """A validated registry entry for one dataset."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_version: str = Field(default="1.0", pattern=r"^1\.\d+$")
    dataset_id: str
    display_name: str = Field(min_length=1)
    domain: DatasetDomain
    task_types: list[str] = Field(default_factory=list)
    source: DatasetSource
    layout: FileLayout
    format: DatasetFormat
    parsing: ParsingSpec = Field(default_factory=ParsingSpec)
    time: TimeSpec | None = None
    columns: list[ColumnSpec] = Field(default_factory=list)
    verification: dict[str, VerificationStatus] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)

    # -- validation ---------------------------------------------------------

    @field_validator("dataset_id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        try:
            return validate_dataset_id(value)
        except InvalidDatasetIdError as exc:  # pragma: no cover - re-raised typed
            raise ValueError(exc.message) from exc

    @field_validator("verification")
    @classmethod
    def _validate_verification_keys(
        cls, value: dict[str, VerificationStatus]
    ) -> dict[str, VerificationStatus]:
        unknown = sorted(set(value) - set(TRACKED_VERIFICATION_FIELDS))
        if unknown:
            raise ValueError(
                "verification contains unknown field paths: "
                f"{unknown}. Known paths: {list(TRACKED_VERIFICATION_FIELDS)}"
            )
        return value

    @model_validator(mode="after")
    def _validate_columns_and_time(self) -> "DatasetDefinition":
        names = [column.name for column in self.columns]
        if len(names) != len(set(names)):
            duplicates = sorted({name for name in names if names.count(name) > 1})
            raise ValueError(f"columns contains duplicate names: {duplicates}")

        if self.time is not None and self.time.column not in names:
            raise ValueError(
                f"time.column '{self.time.column}' is not declared in columns."
            )

        timestamp_columns = [
            column.name for column in self.columns if column.role is ColumnRole.TIMESTAMP
        ]
        if self.time is not None and self.time.column not in timestamp_columns:
            raise ValueError(
                f"time.column '{self.time.column}' must be declared with role 'timestamp'."
            )
        if self.time is None and timestamp_columns:
            raise ValueError(
                "timestamp columns are declared but no time specification is present."
            )
        return self

    # -- derived views ------------------------------------------------------

    @property
    def target_columns(self) -> list[str]:
        return [c.name for c in self.columns if c.role is ColumnRole.TARGET]

    @property
    def feature_columns(self) -> list[str]:
        return [c.name for c in self.columns if c.role is ColumnRole.FEATURE]

    @property
    def required_columns(self) -> list[str]:
        """Declared columns marked ``required`` (used for missing-column severity)."""

        return [c.name for c in self.columns if c.required]

    @property
    def timestamp_column(self) -> str | None:
        return self.time.column if self.time is not None else None

    @property
    def feature_roles_resolved(self) -> bool:
        """Whether feature roles are confirmed by the definition."""

        return bool(self.feature_columns)

    @property
    def target_roles_resolved(self) -> bool:
        """Whether target roles are confirmed by the definition."""

        return bool(self.target_columns)

    @property
    def feature_role_status(self) -> RoleResolutionStatus:
        """Resolution state of *feature* roles only."""

        return (
            RoleResolutionStatus.RESOLVED
            if self.feature_roles_resolved
            else RoleResolutionStatus.UNRESOLVED
        )

    @property
    def target_role_status(self) -> RoleResolutionStatus:
        """Resolution state of *target* roles only."""

        return (
            RoleResolutionStatus.RESOLVED
            if self.target_roles_resolved
            else RoleResolutionStatus.UNRESOLVED
        )

    @property
    def role_resolution_status(self) -> RoleResolutionStatus:
        """Aggregate role-resolution state used for reporting.

        Phase A emits ``RESOLVED`` only when both feature and target roles are
        declared. ``PARTIAL`` is reserved for future methodology-driven resolution
        and is therefore not produced here.
        """

        if self.feature_roles_resolved and self.target_roles_resolved:
            return RoleResolutionStatus.RESOLVED
        return RoleResolutionStatus.UNRESOLVED

    # -- verification -------------------------------------------------------

    def is_verified(self, field_path: str) -> bool:
        """Whether a tracked field is explicitly marked verified."""

        return self.verification.get(field_path) is VerificationStatus.VERIFIED

    @property
    def pending_verification_fields(self) -> list[str]:
        """Tracked fields that are not marked verified.

        A field absent from ``verification`` is treated as pending, so metadata is
        never assumed verified by omission.
        """

        return [
            name for name in TRACKED_VERIFICATION_FIELDS if not self.is_verified(name)
        ]

    @property
    def format_supported(self) -> bool:
        """Whether a working adapter exists for the declared format."""

        return self.format.is_implemented


__all__ = [
    "TRACKED_VERIFICATION_FIELDS",
    "AcquisitionMode",
    "ColumnSpec",
    "DatasetDefinition",
    "DatasetSource",
    "FileLayout",
    "ParsingSpec",
    "TimeSpec",
]
