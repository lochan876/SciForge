"""Closed internal vocabularies for the Dataset Manager.

These enums are the authoritative Dataset Manager vocabulary. They are *internal*:
the shared ``DatasetMetadata`` schema keeps ``format`` and ``preprocessing_status``
as plain strings, and this module never changes that schema. Values are validated
here and passed through to the shared schema as their string values.

Adding a value is an additive change and must be recorded in the module README.
"""

from __future__ import annotations

from enum import Enum


class DatasetFormat(str, Enum):
    """File formats the Dataset Manager can name.

    ``CSV``/``TSV``/``TXT`` are implemented in Phase A and share the delimited
    adapter. ``JSON``/``JSONL``/``PARQUET`` are recognised so that definitions can
    be authored ahead of their adapters, but they are not loadable in Phase A.
    ``NETCDF``/``GRIB`` are declared for future environmental datasets only.
    """

    CSV = "csv"
    TSV = "tsv"
    TXT = "txt"
    JSON = "json"
    JSONL = "jsonl"
    PARQUET = "parquet"
    NETCDF = "netcdf"
    GRIB = "grib"

    @classmethod
    def implemented(cls) -> frozenset["DatasetFormat"]:
        """Formats with a working adapter in Phase A."""

        return frozenset({cls.CSV, cls.TSV, cls.TXT})

    @property
    def is_implemented(self) -> bool:
        return self in self.implemented()


class DelimiterStyle(str, Enum):
    """Declared delimiter character for delimited text datasets.

    The value is the literal separator, except ``WHITESPACE`` which means
    "one or more whitespace characters" (USGS-style space-separated tables).
    Delimiters are declared in definitions; they are not guessed at read time.
    """

    COMMA = ","
    TAB = "\t"
    SEMICOLON = ";"
    PIPE = "|"
    WHITESPACE = "whitespace"

    @classmethod
    def from_token(cls, token: str) -> "DelimiterStyle":
        """Resolve a symbolic name (``"tab"``) or a literal character.

        Definitions are written by humans, so ``delimiter: tab`` is preferred over
        an escape sequence in YAML. Literal characters are accepted as well because
        they are unambiguous for ``,`` ``;`` and ``|``.

        Raises:
            ValueError: if the token is not a known delimiter.
        """

        text = token.strip().lower()
        aliases = {
            "comma": cls.COMMA,
            "tab": cls.TAB,
            "tabs": cls.TAB,
            "semicolon": cls.SEMICOLON,
            "pipe": cls.PIPE,
            "whitespace": cls.WHITESPACE,
            "space": cls.WHITESPACE,
        }
        if text in aliases:
            return aliases[text]
        for member in cls:
            if member.value == token:
                return member
        raise ValueError(
            f"Unknown delimiter '{token}'. Use one of "
            f"{sorted(aliases)} or a literal separator character."
        )


class PreprocessingStatus(str, Enum):
    """State of a specific dataset artifact (shared schema field values).

    ``RAW`` and ``INSPECTED`` describe artifacts inside the raw-data root.
    ``VALIDATED`` means a validation report was produced for the artifact.
    ``PREPARED`` and ``PREPARATION_FAILED`` are reserved for the preparation
    phase (not implemented in Phase A) and must not be emitted yet.
    """

    RAW = "raw"
    INSPECTED = "inspected"
    VALIDATED = "validated"
    PREPARED = "prepared"
    PREPARATION_FAILED = "preparation_failed"


class RoleResolutionStatus(str, Enum):
    """Whether feature/target roles for a dataset are known.

    Only two states are meaningful for a single inspection:

    * ``RESOLVED`` - the dataset definition declares at least one feature and one
      target column, so ``DatasetMetadata`` may be populated from the definition.
    * ``UNRESOLVED`` - roles are not confirmed. ``DatasetMetadata`` projections
      must then carry empty lists, which mean *unresolved*, never *verified empty*.

    ``PARTIAL`` is defined for future methodology-driven resolution and is not
    emitted in Phase A.
    """

    RESOLVED = "resolved"
    PARTIAL = "partial"
    UNRESOLVED = "unresolved"


class ColumnRole(str, Enum):
    """Declared role of a column in a dataset definition.

    Roles come from the definition only. Phase A never infers a role from data, so
    ``UNRESOLVED`` means "column exists, its modelling role is not confirmed".
    """

    TIMESTAMP = "timestamp"
    TARGET = "target"
    FEATURE = "feature"
    ENTITY = "entity"
    UNRESOLVED = "unresolved"
    IGNORE = "ignore"


class DatasetDomain(str, Enum):
    """Research domains supported by SciForge."""

    ENERGY = "energy"
    WEATHER_CLIMATE = "weather_climate"
    WATER = "water"
    POLLUTION = "pollution"


class ChronologyOrder(str, Enum):
    """Whether a time column is declared to be sorted ascending."""

    ASCENDING = "ascending"
    UNSPECIFIED = "unspecified"


class InspectionMode(str, Enum):
    """How much of a dataset file an inspection may read.

    ``SAMPLED`` reads a bounded head sample only. ``FULL`` additionally streams the
    whole file once for exact counts. The mode is recorded on every result.
    """

    SAMPLED = "sampled"
    FULL = "full"


class RowCountStatus(str, Enum):
    """Provenance of a reported row count.

    Only ``EXACT`` counts may ever be written to ``DatasetMetadata.sample_count``.
    """

    EXACT = "exact"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"


class StatisticsStatus(str, Enum):
    """Whether reported column statistics cover the file or only a sample."""

    SAMPLED = "sampled"
    EXACT = "exact"


class DuplicateDetectionStatus(str, Enum):
    """How duplicate timestamps were detected in a full streaming pass.

    ``EXACT`` - the whole input was verified monotonically non-decreasing, so
    every repeat is adjacent to the value it repeats and the count is global.
    ``WINDOWED`` - ordering could not be verified, so only duplicates within a
    bounded window were counted; the count is not a global total.
    ``SAMPLED`` - the count comes from the head sample only.
    ``UNAVAILABLE`` - detection could not be performed (e.g. unparseable values).
    """

    EXACT = "exact"
    WINDOWED = "windowed"
    SAMPLED = "sampled"
    UNAVAILABLE = "unavailable"


class VerificationStatus(str, Enum):
    """Per-field verification state for registry definitions.

    Metadata that has not been checked against the real dataset must be marked
    ``PENDING``; the registry then emits a warning instead of pretending the value
    is confirmed.
    """

    VERIFIED = "verified"
    PENDING = "pending"


__all__ = [
    "ChronologyOrder",
    "ColumnRole",
    "DatasetDomain",
    "DatasetFormat",
    "DelimiterStyle",
    "DuplicateDetectionStatus",
    "InspectionMode",
    "PreprocessingStatus",
    "RoleResolutionStatus",
    "RowCountStatus",
    "StatisticsStatus",
    "VerificationStatus",
]
