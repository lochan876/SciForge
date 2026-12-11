"""Bounded inspection of dataset files.

Inspection answers "what is actually in this file?" without assuming anything and
without loading large files into memory:

* A **bounded head sample** (``settings.inspection_sample_rows``) supplies dtypes,
  column names and sampled statistics. Sampling is reported explicitly, including
  for dtype inference.
* In ``FULL`` mode the file is streamed once, in chunks, for exact row counts,
  exact time statistics and exact missing-value counts.
* Duplicate timestamps are counted **two ways in the same pass**, both in constant
  memory. Adjacent equality is counted exactly for any input, and a reference-
  counted window over ``settings.duplicate_window`` preceding rows catches repeats
  that are further apart. When the whole file was verified monotonically
  non-decreasing every duplicate must be adjacent, so the exact count is
  reported as ``EXACT``; otherwise the bounded count is reported as
  ``WINDOWED``. Neither mode accumulates an unbounded set of timestamps.

Nothing is inferred about feature/target roles: roles come from the definition,
and unresolved roles stay unresolved. Source files are only ever opened for
reading, and every read is subject to ``settings.max_inspection_file_bytes``.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from backend.app.dataset_manager.errors import (
    DatasetFileNotFoundError,
    DatasetParsingError,
    IssueCode,
    IssueSeverity,
    ValidationIssue,
)
from backend.app.dataset_manager.fingerprint import file_fingerprint
from backend.app.dataset_manager.formats.base import get_adapter
from backend.app.dataset_manager.registry.models import DatasetDefinition
from backend.app.dataset_manager.settings import DatasetManagerSettings
from backend.app.dataset_manager.vocabulary import (
    ChronologyOrder,
    ColumnRole,
    DuplicateDetectionStatus,
    InspectionMode,
    PreprocessingStatus,
    RoleResolutionStatus,
    RowCountStatus,
    StatisticsStatus,
)

#: Lines sampled when estimating the average row width for large files.
_ROW_WIDTH_SAMPLE_LINES = 100

#: Maximum number of offending row numbers reported per time issue.
_MAX_REPORTED_ROWS = 20


def normalise_inspection_mode(mode: InspectionMode | str) -> InspectionMode:
    """Coerce a mode value or name into :class:`InspectionMode`.

    Raises:
        ValueError: if the value is not a supported inspection mode.
    """

    if isinstance(mode, InspectionMode):
        return mode
    try:
        return InspectionMode(mode)
    except ValueError as exc:
        raise ValueError(
            f"Invalid inspection mode {mode!r}; expected one of "
            f"{[member.value for member in InspectionMode]}."
        ) from exc


class ColumnProfile(BaseModel):
    """Profile of one column, with the provenance of each statistic."""

    model_config = ConfigDict(extra="forbid")

    name: str
    declared: bool
    role: ColumnRole | None = None
    dtype: str
    dtype_status: StatisticsStatus
    declared_dtype: str | None = None
    declared_dtype_matches: bool | None = None
    non_null: int
    null_count: int
    statistics_status: StatisticsStatus
    distinct_count: int | None = None
    sample_values: list[str] = Field(default_factory=list)


class TimeProfile(BaseModel):
    """What is known about the dataset's time column.

    ``statistics_status`` distinguishes sampled from exact statistics.
    ``duplicate_detection`` states whether ``duplicate_count`` is exact, windowed or
    unavailable, and the count is always the one that matches the stated status:
    an ``exact`` count is global, a ``windowed`` count is bounded by
    ``duplicate_window`` (reported only in that case, otherwise ``None``).
    ``declared_ordering`` echoes the definition; it is not applied.
    """

    model_config = ConfigDict(extra="forbid")

    column: str
    format: str | None = None
    timezone: str | None = None
    frequency: str | None = None
    declared_ordering: ChronologyOrder = ChronologyOrder.UNSPECIFIED
    min_value: str | None = None
    max_value: str | None = None
    statistics_status: StatisticsStatus
    monotonic_increasing: bool | None = None
    duplicate_count: int | None = None
    duplicate_detection: DuplicateDetectionStatus = DuplicateDetectionStatus.UNAVAILABLE
    duplicate_window: int | None = None
    unparseable_count: int | None = None


class MissingValueSummary(BaseModel):
    """Missing-value counts per column plus the affected row count."""

    model_config = ConfigDict(extra="forbid")

    statistics_status: StatisticsStatus
    rows_with_any_missing: int
    columns: dict[str, int] = Field(default_factory=dict)
    missing_tokens: list[str] = Field(default_factory=list)


class InspectionResult(BaseModel):
    """Outcome of inspecting one dataset file."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    artifact_path: str
    file_location: str
    format: str
    delimiter: str | None = None
    encoding: str | None = None
    parsed_row_count: int
    file_size_bytes: int
    mode: InspectionMode
    preprocessing_status: PreprocessingStatus = PreprocessingStatus.INSPECTED

    row_count: int | None = None
    row_count_status: RowCountStatus = RowCountStatus.UNKNOWN

    columns: list[ColumnProfile] = Field(default_factory=list)
    time: TimeProfile | None = None
    missing: MissingValueSummary | None = None
    fingerprint: str | None = None
    role_resolution_status: RoleResolutionStatus = RoleResolutionStatus.UNRESOLVED
    issues: list[ValidationIssue] = Field(default_factory=list)
    inspected_at: datetime


class _FullPassState:
    """Accumulator for the single full streaming pass."""

    def __init__(self, columns: list[str], duplicate_window: int) -> None:
        self.total_rows = 0
        self.null_counts: dict[str, int] = dict.fromkeys(columns, 0)
        self.rows_with_any_missing = 0
        self.min_value: pd.Timestamp | None = None
        self.max_value: pd.Timestamp | None = None
        self.monotonic = True
        self.previous: pd.Timestamp | None = None
        self.unparseable = 0
        self.unparseable_rows: list[int] = []

        # Adjacent-repeat counting. This is exact for any series, not only
        # monotonic ones: every repeat is counted against the value immediately
        # before it, so a run of length N yields exactly N - 1 duplicates. Memory
        # is constant (one stored timestamp) regardless of run length.
        self.adjacent_duplicates = 0

        # Bounded-window counting. This observes duplicates up to
        # ``duplicate_window`` rows apart, and is only used when the adjacent
        # count cannot be presented as a global exact result.
        self.windowed_duplicates = 0
        self._window_size = duplicate_window
        self._recent: deque[pd.Timestamp] = deque()
        # A value is retained in the set while it is still inside the deque, so
        # repeats inside the window are all seen.
        self._recent_counts: dict[pd.Timestamp, int] = {}


class DatasetInspector:
    """Inspects dataset files described by registry definitions."""

    def __init__(self, settings: DatasetManagerSettings | None = None) -> None:
        self._settings = settings or DatasetManagerSettings()

    @property
    def settings(self) -> DatasetManagerSettings:
        return self._settings

    def inspect(
        self,
        definition: DatasetDefinition,
        artifact_path: Path,
        *,
        file_location: str,
        mode: InspectionMode | str = InspectionMode.SAMPLED,
        fingerprint: bool = False,
    ) -> InspectionResult:
        """Inspect a dataset artifact.

        Args:
            definition: Registry definition describing the dataset.
            artifact_path: Resolved path of the file to inspect.
            file_location: Location to record in results, relative to its root.
            mode: ``SAMPLED`` for a bounded read, ``FULL`` for exact statistics too.
                Accepts an enum member or its string value.
            fingerprint: Whether to compute the streaming SHA-256 of the file.

        Raises:
            ValueError: if ``mode`` is not a supported inspection mode.
            DatasetFileNotFoundError: if the artifact is missing.
            """
        mode_value = normalise_inspection_mode(mode)

        path = Path(artifact_path)
        if not path.is_file():
            raise DatasetFileNotFoundError(
                "Dataset file not found.", details={"path": str(path)}
            )

        file_size = path.stat().st_size
        if file_size > self._settings.max_inspection_file_bytes:
            raise DatasetParsingError(
                "Dataset file exceeds the configured inspection size limit.",
                details={
                    "path": str(path),
                    "file_size_bytes": file_size,
                    "max_inspection_file_bytes": self._settings.max_inspection_file_bytes,
                },
            )

        adapter = get_adapter(
            definition.format,
            definition.parsing,
            max_file_bytes=self._settings.max_inspection_file_bytes,
        )
        issues: list[ValidationIssue] = []

        sample = adapter.read_head(path, nrows=self._settings.inspection_sample_rows)

        row_count, row_count_status = self._resolve_row_count(
            adapter=adapter,
            path=path,
            sample_rows=len(sample),
            file_size=file_size,
            mode=mode_value,
        )

        columns = self._profile_columns(sample, definition)
        missing = self._summarise_missing(sample, definition)
        time_profile = self._profile_time_sample(sample, definition)

        if mode_value == InspectionMode.FULL:
            row_count = adapter.count_rows(path)
            row_count_status = RowCountStatus.EXACT
            time_profile, missing, issues = self._run_full_pass(
                adapter, path, definition, sample, missing, issues
            )

        issues.extend(self._structural_issues(definition, columns, missing))
        issues.extend(self._time_issues(definition, time_profile, mode_value))

        if row_count_status is RowCountStatus.ESTIMATED:
            issues.append(
                ValidationIssue(
                    code=IssueCode.SAMPLE_LIMITED,
                    severity=IssueSeverity.WARNING,
                    message=(
                        f"Row count {row_count} is an estimate derived from file size "
                        "and average row width, not an exact count."
                    ),
                    field="row_count",
                )
            )

        fingerprint_value = file_fingerprint(path) if fingerprint else None

        return InspectionResult(
            dataset_id=definition.dataset_id,
            artifact_path=str(path),
            file_location=file_location,
            format=definition.format.value,
            delimiter=(
                definition.parsing.delimiter.value
                if definition.parsing.delimiter is not None
                else None
            ),
            encoding=definition.parsing.encoding,
            parsed_row_count=len(sample),
            file_size_bytes=file_size,
            mode=mode_value,
            row_count=row_count,
            row_count_status=row_count_status,
            columns=columns,
            time=time_profile,
            missing=missing,
            fingerprint=fingerprint_value,
            role_resolution_status=definition.role_resolution_status,
            issues=issues,
            inspected_at=datetime.now(timezone.utc),
        )

    # -- row counting -------------------------------------------------------

    def _resolve_row_count(
        self,
        *,
        adapter: object,
        path: Path,
        sample_rows: int,
        file_size: int,
        mode: InspectionMode,
    ) -> tuple[int | None, RowCountStatus]:
        """Exact count in FULL mode; cheap estimate otherwise.

        The estimate uses the head sample's row width against the file size and is
        explicitly labelled ``ESTIMATED``. Only exact counts may reach
        ``DatasetMetadata.sample_count``.
        """

        if mode == InspectionMode.FULL:
            return adapter.count_rows(path), RowCountStatus.EXACT

        if sample_rows == 0:
            return 0, RowCountStatus.EXACT

        average_row_width = self._average_row_width(path, sample_rows, file_size)
        if average_row_width <= 0:
            return None, RowCountStatus.UNKNOWN
        return round(file_size / average_row_width), RowCountStatus.ESTIMATED

    def _average_row_width(self, path: Path, sample_rows: int, file_size: int) -> float:
        """Average encoded line width over a bounded number of sample lines."""

        widths: list[int] = []
        try:
            with open(path, "rb") as handle:
                for _ in range(_ROW_WIDTH_SAMPLE_LINES):
                    line = handle.readline()
                    if not line:
                        break
                    widths.append(len(line))
        except OSError:
            return 0.0
        if not widths:
            return 0.0
        width = sum(widths) / len(widths)
        return width if width > 0 else file_size / sample_rows

    # -- profiles -----------------------------------------------------------

    def _profile_columns(
        self,
        sample: pd.DataFrame,
        definition: DatasetDefinition,
    ) -> list[ColumnProfile]:
        declared = {column.name: column for column in definition.columns}
        profiles: list[ColumnProfile] = []
        for name in sample.columns:
            series = sample[name]
            spec = declared.get(str(name))
            inferred_dtype = str(series.dtype)
            declared_dtype = spec.dtype if spec is not None else None
            profiles.append(
                ColumnProfile(
                    name=str(name),
                    declared=spec is not None,
                    role=spec.role if spec is not None else None,
                    dtype=inferred_dtype,
                    # Dtypes are inferred from the sampled head only.
                    dtype_status=StatisticsStatus.SAMPLED,
                    declared_dtype=declared_dtype,
                    declared_dtype_matches=(
                        dtypes_are_compatible(declared_dtype, inferred_dtype)
                        if declared_dtype is not None
                        else None
                    ),
                    non_null=int(series.notna().sum()),
                    null_count=int(series.isna().sum()),
                    statistics_status=StatisticsStatus.SAMPLED,
                    distinct_count=int(series.nunique(dropna=True)),
                    sample_values=[str(v) for v in series.dropna().head(3).tolist()],
                )
            )
        return profiles

    def _summarise_missing(
        self,
        sample: pd.DataFrame,
        definition: DatasetDefinition,
    ) -> MissingValueSummary:
        if sample.empty:
            return MissingValueSummary(
                statistics_status=StatisticsStatus.SAMPLED,
                rows_with_any_missing=0,
                columns={},
                missing_tokens=list(definition.parsing.missing_tokens),
            )
        return MissingValueSummary(
            statistics_status=StatisticsStatus.SAMPLED,
            rows_with_any_missing=int(sample.isna().any(axis=1).sum()),
            columns={str(name): int(sample[name].isna().sum()) for name in sample.columns},
            missing_tokens=list(definition.parsing.missing_tokens),
        )

    def _profile_time_sample(
        self,
        sample: pd.DataFrame,
        definition: DatasetDefinition,
    ) -> TimeProfile | None:
        """Time profile from the head sample (always ``sampled``)."""

        if definition.time is None:
            return None

        column = definition.time.column
        profile = TimeProfile(
            column=column,
            format=definition.time.format,
            timezone=definition.time.timezone,
            frequency=definition.time.frequency,
            declared_ordering=definition.time.ordering,
            statistics_status=StatisticsStatus.SAMPLED,
        )
        if column not in sample.columns:
            return profile

        parsed = _parse_time_series(sample[column], definition.time.format)
        if parsed is None:
            return profile

        profile.min_value = _isoformat(parsed.min())
        profile.max_value = _isoformat(parsed.max())
        profile.monotonic_increasing = bool(parsed.is_monotonic_increasing)
        profile.duplicate_count = int(parsed.duplicated().sum())
        profile.duplicate_detection = DuplicateDetectionStatus.SAMPLED
        profile.unparseable_count = int(parsed.isna().sum())
        return profile

    # -- full streaming pass ------------------------------------------------

    def _run_full_pass(
        self,
        adapter: object,
        path: Path,
        definition: DatasetDefinition,
        sample: pd.DataFrame,
        missing: MissingValueSummary,
        issues: list[ValidationIssue],
    ) -> tuple[TimeProfile | None, MissingValueSummary, list[ValidationIssue]]:
        """Stream the file once for exact row, time and missing-value statistics."""

        columns = [str(name) for name in sample.columns]
        state = _FullPassState(columns, self._settings.duplicate_window)
        time_column = definition.time.column if definition.time is not None else None

        for chunk in adapter.iter_chunks(
            path, chunksize=self._settings.inspection_chunk_size
        ):
            self._accumulate_missing(state, chunk)
            if time_column is not None and time_column in chunk.columns:
                self._accumulate_time(state, chunk[time_column], definition)
            state.total_rows += len(chunk)

        exact_missing = MissingValueSummary(
            statistics_status=StatisticsStatus.EXACT,
            rows_with_any_missing=state.rows_with_any_missing,
            columns=state.null_counts,
            missing_tokens=missing.missing_tokens,
        )

        time_profile: TimeProfile | None = None
        if definition.time is not None:
            detection = _duplicate_detection_status(state, definition)

            # Report the count that matches the status. A count produced by
            # bounded windowing is never presented as an exact global count.
            if detection is DuplicateDetectionStatus.EXACT:
                reported_duplicates: int | None = state.adjacent_duplicates
            elif detection is DuplicateDetectionStatus.WINDOWED:
                reported_duplicates = state.windowed_duplicates
            else:
                reported_duplicates = None

            time_profile = TimeProfile(
                column=definition.time.column,
                format=definition.time.format,
                timezone=definition.time.timezone,
                frequency=definition.time.frequency,
                declared_ordering=definition.time.ordering,
                min_value=_isoformat(state.min_value) if state.min_value is not None else None,
                max_value=_isoformat(state.max_value) if state.max_value is not None else None,
                statistics_status=(
                    StatisticsStatus.EXACT
                    if state.unparseable == 0
                    else StatisticsStatus.SAMPLED
                ),
                monotonic_increasing=state.monotonic if state.unparseable == 0 else None,
                duplicate_count=reported_duplicates,
                duplicate_detection=detection,
                duplicate_window=(
                    self._settings.duplicate_window
                    if detection is DuplicateDetectionStatus.WINDOWED
                    else None
                ),
                unparseable_count=state.unparseable,
            )

            if state.unparseable > 0:
                issues.append(
                    ValidationIssue(
                        code=IssueCode.TIME_PARSE_FAILED,
                        severity=IssueSeverity.ERROR,
                        message=(
                            f"{state.unparseable} timestamp value(s) in column "
                            f"'{definition.time.column}' could not be parsed; they are "
                            "reported, not discarded silently."
                        ),
                        field="time.column",
                        column=definition.time.column,
                        details={
                            "column": definition.time.column,
                            "unparseable_count": state.unparseable,
                            "format": definition.time.format,
                            "row_numbers": [n + 1 for n in state.unparseable_rows],
                            "row_number_note": (
                                "1-based data-row numbers (header and comment lines "
                                "excluded)"
                            ),
                        },
                    )
                )

            if detection is DuplicateDetectionStatus.WINDOWED:
                issues.append(
                    ValidationIssue(
                        code=IssueCode.WINDOWED_DUPLICATE_DETECTION,
                        severity=IssueSeverity.WARNING,
                        message=(
                            "Duplicate timestamps were detected within a bounded window "
                            f"of {self._settings.duplicate_window} rows; duplicates "
                            "further apart are not detected. The reported count is "
                            "therefore a windowed count, not a global exact count."
                        ),
                        field="time",
                        column=definition.time.column,
                        details={
                            "window": self._settings.duplicate_window,
                            "reported_count": reported_duplicates,
                            "count_semantics": "windowed",
                        },
                    )
                )

        return time_profile, exact_missing, issues

    @staticmethod
    def _accumulate_missing(state: _FullPassState, chunk: pd.DataFrame) -> None:
        nulls = chunk.isna()
        for name in chunk.columns:
            key = str(name)
            if key in state.null_counts:
                state.null_counts[key] += int(nulls[name].sum())
        state.rows_with_any_missing += int(nulls.any(axis=1).sum())

    def _accumulate_time(
        self,
        state: _FullPassState,
        series: pd.Series,
        definition: DatasetDefinition,
    ) -> None:
        time_format = definition.time.format if definition.time is not None else None
        parsed = _parse_time_series(series, time_format, on_error_values=True)
        if parsed is None:  # pragma: no cover - defensive
            return

        invalid = parsed.isna()
        if invalid.any():
            base = state.total_rows
            # The cap is global: earlier chunks have already filled part of the
            # budget, so only the remaining slots are claimed here. The count
            # itself is always incremented in full, so it stays exact.
            remaining = _MAX_REPORTED_ROWS - len(state.unparseable_rows)
            if remaining > 0:
                offset_positions = invalid.to_numpy().nonzero()[0][:remaining]
                for offset in offset_positions:
                    state.unparseable_rows.append(base + int(offset))
            state.unparseable += int(invalid.sum())

        for value in parsed.tolist():
            if value is None or value is pd.NaT:
                continue
            if state.previous is not None:
                if value < state.previous:
                    state.monotonic = False
                elif value == state.previous:
                    # Adjacent repeat: exact for any input, constant memory.
                    state.adjacent_duplicates += 1
            state.previous = value

            # Bounded-window detection. The multiset is reference-counted so an
            # evicted value that is still present inside the window keeps
            # matching; a plain set would forget it and undercount long runs.
            if state._recent_counts.get(value):  # noqa: SLF001
                state.windowed_duplicates += 1  # noqa: SLF001
            state._recent.append(value)  # noqa: SLF001
            state._recent_counts[value] = state._recent_counts.get(value, 0) + 1  # noqa: SLF001
            if len(state._recent) > state._window_size:  # noqa: SLF001
                evicted = state._recent.popleft()  # noqa: SLF001
                left = state._recent_counts[evicted] - 1  # noqa: SLF001
                if left:
                    state._recent_counts[evicted] = left  # noqa: SLF001
                else:
                    del state._recent_counts[evicted]  # noqa: SLF001

            if state.min_value is None or value < state.min_value:
                state.min_value = value
            if state.max_value is None or value > state.max_value:
                state.max_value = value

    # -- issues -------------------------------------------------------------

    def _time_issues(
        self,
        definition: DatasetDefinition,
        time_profile: TimeProfile | None,
        mode: InspectionMode,
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        if definition.time is None or time_profile is None:
            return issues

        declared_ascending = definition.time.ordering == ChronologyOrder.ASCENDING
        violated = (
            declared_ascending
            and mode == InspectionMode.FULL
            and time_profile.monotonic_increasing is False
        )
        if violated:
            issues.append(
                ValidationIssue(
                    code=IssueCode.CHRONOLOGY_ORDER_VIOLATION,
                    severity=IssueSeverity.ERROR,
                    message=(
                        f"Time column '{time_profile.column}' is declared ascending "
                        "but is not monotonically increasing."
                    ),
                    field="time.ordering",
                    column=time_profile.column,
                    details={"declared_ordering": ChronologyOrder.ASCENDING.value},
                )
            )
        return issues

    def _structural_issues(
        self,
        definition: DatasetDefinition,
        columns: list[ColumnProfile],
        missing: MissingValueSummary | None,
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        present = {column.name for column in columns}

        for declared in definition.columns:
            if declared.name in present:
                continue
            severity = (
                IssueSeverity.ERROR if declared.required else IssueSeverity.WARNING
            )
            issues.append(
                ValidationIssue(
                    code=(
                        IssueCode.REQUIRED_COLUMN_MISSING
                        if declared.required
                        else IssueCode.DECLARED_COLUMN_MISSING
                    ),
                    severity=severity,
                    message=(
                        f"Declared column '{declared.name}' "
                        f"({'required' if declared.required else 'optional'}) "
                        "is not present in the file."
                    ),
                    column=declared.name,
                )
            )

        time_column = definition.timestamp_column
        if time_column is not None and time_column not in present:
            issues.append(
                ValidationIssue(
                    code=IssueCode.TIME_COLUMN_MISSING,
                    severity=IssueSeverity.ERROR,
                    message=f"Time column '{time_column}' is missing from the file.",
                    field="time.column",
                    column=time_column,
                )
            )

        mismatched = [
            {"column": column.name,
             "declared": column.declared_dtype,
             "inferred": column.dtype}
            for column in columns
            if column.declared_dtype_matches is False
        ]
        if mismatched:
            issues.append(
                ValidationIssue(
                    code=IssueCode.DECLARED_DTYPE_MISMATCH,
                    severity=IssueSeverity.WARNING,
                    message=(
                        f"{len(mismatched)} column(s) do not match their declared dtype "
                        "(inferred from the sampled head only)."
                    ),
                    field="columns",
                    details={"mismatches": mismatched},
                )
            )

        undeclared = sorted(present - {c.name for c in definition.columns})
        if undeclared and definition.columns:
            issues.append(
                ValidationIssue(
                    code=IssueCode.UNDECLARED_COLUMNS,
                    severity=IssueSeverity.INFO,
                    message=(
                        f"{len(undeclared)} column(s) present in the file are not "
                        "declared in the definition."
                    ),
                    field="columns",
                    details={"columns": undeclared},
                )
            )

        if missing is not None:
            affected = sorted(n for n, c in missing.columns.items() if c > 0)
            if affected:
                issues.append(
                    ValidationIssue(
                        code=IssueCode.MISSING_VALUES_PRESENT,
                        severity=IssueSeverity.WARNING,
                        message=(
                            "Missing values were observed. They are reported, never "
                            "removed."
                        ),
                        field="columns",
                        details={
                            "columns": affected,
                            "statistics_status": missing.statistics_status.value,
                        },
                    )
                )

        if definition.role_resolution_status is RoleResolutionStatus.UNRESOLVED:
            issues.append(
                ValidationIssue(
                    code=IssueCode.ROLES_UNRESOLVED,
                    severity=IssueSeverity.INFO,
                    message=(
                        "Feature and/or target roles are not confirmed by the "
                        "definition; DatasetMetadata projections will use empty lists."
                    ),
                    field="columns",
                )
            )

        return issues


#: Equivalence groups for dtype comparison. A declared dtype matches an inferred
#: dtype when both normalise into the same family.
_DTYPE_FAMILIES: dict[str, str] = {
    "int": "integer",
    "int8": "integer",
    "int16": "integer",
    "int32": "integer",
    "int64": "integer",
    "uint8": "integer",
    "uint16": "integer",
    "uint32": "integer",
    "uint64": "integer",
    "float": "float",
    "float16": "float",
    "float32": "float",
    "float64": "float",
    "double": "float",
    "bool": "boolean",
    "boolean": "boolean",
    "object": "string",
    "str": "string",
    "string": "string",
    "category": "string",
}


def _duplicate_detection_status(
    state: _FullPassState,
    definition: DatasetDefinition,
) -> DuplicateDetectionStatus:
    """Decide how honestly the duplicate count may be described.

    ``EXACT`` requires both of:

    1. every timestamp parsed, so no value was skipped; and
    2. the series was verified monotonically non-decreasing across the **whole**
       file, not just a window.

    Condition 2 is sufficient: in a non-decreasing series every duplicate is
    necessarily adjacent to the value it repeats, so counting adjacent equality
    captures every repeat. It is also necessary: any out-of-order step is a
    decrease, which clears ``monotonic``, so a violation can never leave an exact
    claim behind.

    Otherwise the honest answer is the bounded one: ``WINDOWED`` when timestamps
    were all parseable, ``UNAVAILABLE`` when they were not.
    """

    if state.unparseable > 0:
        return DuplicateDetectionStatus.UNAVAILABLE

    if state.monotonic:
        return DuplicateDetectionStatus.EXACT

    return DuplicateDetectionStatus.WINDOWED


def dtypes_are_compatible(declared: str | None, inferred: str | None) -> bool | None:
    """Whether a declared dtype is compatible with an inferred one.

    Returns ``None`` when either side is unknown, ``True`` for a same-family match
    and ``False`` otherwise. ``datetime64[...]`` is compared by prefix, since
    pandas reports the resolution in brackets.
    """

    if not declared or not inferred:
        return None

    declared_norm = declared.strip().lower()
    inferred_norm = inferred.strip().lower()

    if declared_norm.startswith("datetime") or inferred_norm.startswith("datetime"):
        return declared_norm.startswith("datetime") and inferred_norm.startswith(
            "datetime"
        )

    declared_family = _DTYPE_FAMILIES.get(declared_norm)
    inferred_family = _DTYPE_FAMILIES.get(inferred_norm)
    if declared_family is None and inferred_family is None:
        return declared_norm == inferred_norm
    return declared_family == inferred_family


def _parse_time_series(
    series: pd.Series,
    time_format: str | None,
    *,
    on_error_values: bool = False,
) -> pd.Series | None:
    """Parse a time series, returning ``None`` when parsing is unavailable.

    ``on_error_values`` uses ``errors="coerce"`` (producing NaT for unparseable
    values); otherwise the same coercion applies but failures are reported by the
    caller through the resulting NaT entries.
    """

    try:
        if time_format:
            return pd.to_datetime(series, format=time_format, errors="coerce")
        return pd.to_datetime(series, errors="coerce")
    except (ValueError, TypeError):
        return None


def _isoformat(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    return str(value)


__all__ = [
    "ColumnProfile",
    "DatasetInspector",
    "InspectionResult",
    "MissingValueSummary",
    "TimeProfile",
    "dtypes_are_compatible",
    "normalise_inspection_mode",
]
