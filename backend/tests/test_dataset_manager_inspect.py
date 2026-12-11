"""Tests for bounded dataset inspection and the shared-schema projection."""

import shutil
from pathlib import Path

import pytest

from backend.app.dataset_manager.errors import (
    DatasetFileNotFoundError,
    DatasetRootEscapeError,
    IssueCode,
    IssueSeverity,
    LayoutAmbiguousError,
    RawDataWriteBlockedError,
    UnsupportedFormatError,
)
from backend.app.dataset_manager.inspect import DatasetInspector
from backend.app.dataset_manager.registry.models import DatasetDefinition
from backend.app.dataset_manager.service import DatasetManager
from backend.app.dataset_manager.settings import DatasetManagerSettings
from backend.app.dataset_manager.vocabulary import (
    ChronologyOrder,
    DatasetFormat,
    DuplicateDetectionStatus,
    InspectionMode,
    RowCountStatus,
    StatisticsStatus,
)
from backend.app.schemas.dataset import DatasetMetadata

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "datasets"


def _definition(**overrides) -> DatasetDefinition:
    payload = {
        "dataset_id": "sample_dataset",
        "display_name": "Sample Dataset",
        "domain": "energy",
        "source": {"provider": "Example Provider"},
        "layout": {"pattern": "simple.csv"},
        "format": "csv",
        "parsing": {"delimiter": "comma"},
        "columns": [
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target", "required": True},
            {"name": "region", "role": "entity"},
        ],
        "time": {"column": "timestamp", "format": "%Y-%m-%dT%H:%M:%SZ", "frequency": "60min"},
    }
    payload.update(overrides)
    return DatasetDefinition.model_validate(payload)


def _custom_file_definition(**overrides) -> DatasetDefinition:
    """Definition matching any single CSV in the dataset directory."""

    payload = {
        "layout": {"pattern": "*.csv"},
        "columns": [
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target"},
        ],
        "time": {"column": "timestamp", "format": "%Y-%m-%dT%H:%M:%SZ"},
    }
    payload.update(overrides)
    return _definition(**payload)


def _settings(raw_root: Path, **overrides) -> DatasetManagerSettings:
    return DatasetManagerSettings(raw_root=raw_root, **overrides)


def _place_fixture(raw_root: Path, dataset_id: str, fixture: str, name: str) -> Path:
    target_dir = raw_root / dataset_id
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / name
    shutil.copyfile(FIXTURES / fixture, target)
    return target


# -- sampled inspection -----------------------------------------------------


def test_sampled_inspection_reports_estimates_not_exact_counts(tmp_path):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    inspector = DatasetInspector(_settings(raw_root))

    result = inspector.inspect(
        _definition(), raw_root / "sample_dataset" / "simple.csv", file_location="sample_dataset/simple.csv"
    )

    assert result.mode is InspectionMode.SAMPLED
    assert result.parsed_row_count == 4
    assert result.row_count_status is RowCountStatus.ESTIMATED
    assert result.row_count is not None
    assert any(issue.code is IssueCode.SAMPLE_LIMITED for issue in result.issues)
    assert result.missing is not None
    assert result.missing.statistics_status is StatisticsStatus.SAMPLED


def test_sampled_inspection_never_reads_more_than_the_sample(tmp_path):
    raw_root = tmp_path / "raw"
    path = raw_root / "sample_dataset" / "simple.csv"
    path.parent.mkdir(parents=True)
    header = "timestamp,load,region\n"
    rows = "".join(f"2020-01-01T00:00:00Z,{i},DE\n" for i in range(500))
    path.write_text(header + rows, encoding="utf-8")

    settings = _settings(raw_root, inspection_sample_rows=10)
    inspector = DatasetInspector(settings)
    result = inspector.inspect(
        _definition(), path, file_location="sample_dataset/simple.csv"
    )

    assert result.parsed_row_count == 10, "inspection must be bounded by the sample size"
    assert result.file_size_bytes > 0
    assert result.row_count_status is RowCountStatus.ESTIMATED


def test_full_inspection_gives_exact_count_and_exact_statistics(tmp_path):
    raw_root = tmp_path / "raw"
    path = _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    inspector = DatasetInspector(_settings(raw_root, inspection_chunk_size=1024))

    result = inspector.inspect(
        _definition(),
        path,
        file_location="sample_dataset/simple.csv",
        mode=InspectionMode.FULL,
    )

    assert result.row_count == 4
    assert result.row_count_status is RowCountStatus.EXACT
    assert result.time is not None
    assert result.time.statistics_status is StatisticsStatus.EXACT
    assert result.time.min_value is not None and result.time.max_value is not None
    assert result.time.monotonic_increasing is True
    assert result.time.duplicate_count == 0


# -- profiles ---------------------------------------------------------------


def test_column_profiles_report_declared_and_undeclared_columns(tmp_path):
    raw_root = tmp_path / "raw"
    path = _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    inspector = DatasetInspector(_settings(raw_root))

    result = inspector.inspect(
        _definition(), path, file_location="sample_dataset/simple.csv"
    )

    by_name = {column.name: column for column in result.columns}
    assert by_name["timestamp"].declared is True
    assert by_name["timestamp"].role is not None
    assert all(column.statistics_status is StatisticsStatus.SAMPLED for column in result.columns)


def test_missing_values_are_reported_never_removed(tmp_path):
    raw_root = tmp_path / "raw"
    path = _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    inspector = DatasetInspector(_settings(raw_root))

    result = inspector.inspect(
        _definition(), path, file_location="sample_dataset/simple.csv"
    )

    assert result.missing is not None
    assert result.missing.columns["load"] == 1
    assert result.missing.rows_with_any_missing == 1
    assert any(
        issue.code is IssueCode.MISSING_VALUES_PRESENT for issue in result.issues
    )
    # The row is still present in the parsed sample: nothing was dropped.
    assert result.parsed_row_count == 4


def test_missing_required_column_is_an_error(tmp_path):
    raw_root = tmp_path / "raw"
    path = _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    definition = _definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "absent_column", "role": "target", "required": True},
        ],
        time={"column": "timestamp", "format": "%Y-%m-%dT%H:%M:%SZ"},
    )
    inspector = DatasetInspector(_settings(raw_root))

    result = inspector.inspect(
        definition, path, file_location="sample_dataset/simple.csv"
    )

    missing = [
        issue for issue in result.issues if issue.code is IssueCode.REQUIRED_COLUMN_MISSING
    ]
    assert len(missing) == 1
    assert missing[0].severity is IssueSeverity.ERROR


def test_undeclared_columns_are_reported_as_info(tmp_path):
    raw_root = tmp_path / "raw"
    path = _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    definition = _definition(
        columns=[{"name": "timestamp", "role": "timestamp", "required": True}],
        time={"column": "timestamp", "format": "%Y-%m-%dT%H:%M:%SZ"},
    )
    inspector = DatasetInspector(_settings(raw_root))

    result = inspector.inspect(
        definition, path, file_location="sample_dataset/simple.csv"
    )

    undeclared = [
        issue for issue in result.issues if issue.code is IssueCode.UNDECLARED_COLUMNS
    ]
    assert len(undeclared) == 1
    assert sorted(undeclared[0].details["columns"]) == ["load", "region"]


# -- projection onto the shared schema -------------------------------------


def test_projection_omits_estimated_row_counts(tmp_path):
    raw_root = tmp_path / "raw"
    definition = _definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target"},
            {"name": "region", "role": "feature"},
        ]
    )
    manager = DatasetManager(
        _registry_with(definition), _settings(raw_root)
    )
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")

    result, metadata = manager.inspect_and_project("sample_dataset")

    assert result.row_count_status is RowCountStatus.ESTIMATED
    assert metadata.sample_count is None, "an estimate must never be stored as sample_count"
    assert isinstance(metadata, DatasetMetadata)


def test_projection_fills_exact_row_count_after_full_inspection(tmp_path):
    raw_root = tmp_path / "raw"
    definition = _definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target"},
            {"name": "region", "role": "feature"},
        ]
    )
    manager = DatasetManager(_registry_with(definition), _settings(raw_root))
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")

    result = manager.inspect("sample_dataset", mode=InspectionMode.FULL, fingerprint=True)
    metadata = manager.to_metadata(definition, result)

    assert metadata.sample_count == 4
    assert metadata.fingerprint is not None
    assert metadata.fingerprint.startswith("sha256:")
    assert metadata.file_location == "sample_dataset/simple.csv"
    assert metadata.preprocessing_status == "inspected"


def test_projection_uses_empty_lists_for_unresolved_roles(tmp_path):
    raw_root = tmp_path / "raw"
    definition = _definition(
        columns=[{"name": "timestamp", "role": "timestamp", "required": True}]
    )
    manager = DatasetManager(_registry_with(definition), _settings(raw_root))
    metadata = manager.to_metadata(definition)

    assert metadata.feature_columns == []
    assert metadata.target_columns == []
    assert definition.role_resolution_status.value == "unresolved"


def test_projection_is_valid_without_inspection():
    definition = _definition()
    manager = DatasetManager(_registry_with(definition), _settings(Path("/tmp/raw")))

    metadata = manager.to_metadata(definition)

    assert isinstance(metadata, DatasetMetadata)
    assert metadata.preprocessing_status == "raw"
    assert metadata.sample_count is None
    assert metadata.file_location is None
    # This definition declares a target but no feature columns, so feature roles
    # stay unresolved and must project as an empty list.
    assert metadata.feature_columns == []
    assert metadata.target_columns == ["load"]


def test_confirmed_target_survives_unresolved_feature_roles():
    """Empty must mean *unresolved for that list*, not a blanket reset."""

    definition = _definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target"},
        ]
    )
    manager = DatasetManager(_registry_with(definition), _settings(Path("/tmp/raw")))

    metadata = manager.to_metadata(definition)

    assert metadata.target_columns == ["load"]
    assert metadata.feature_columns == []
    assert definition.target_role_status.value == "resolved"
    assert definition.feature_role_status.value == "unresolved"


def test_entity_and_ignore_roles_never_leak_into_feature_or_target():
    definition = _definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target"},
            {"name": "region", "role": "entity"},
            {"name": "notes", "role": "ignore"},
            {"name": "row_no", "role": "unresolved"},
        ]
    )
    manager = DatasetManager(_registry_with(definition), _settings(Path("/tmp/raw")))

    metadata = manager.to_metadata(definition)

    assert metadata.target_columns == ["load"]
    assert metadata.feature_columns == []


# -- guard rails ------------------------------------------------------------


def test_unimplemented_format_is_rejected_before_touching_disk(tmp_path):
    raw_root = tmp_path / "raw"
    definition = _definition(format="parquet")
    manager = DatasetManager(_registry_with(definition), _settings(raw_root))

    with pytest.raises(UnsupportedFormatError):
        manager.inspect("sample_dataset")


def test_missing_file_raises_file_not_found(tmp_path):
    raw_root = tmp_path / "raw"
    definition = _definition()
    manager = DatasetManager(_registry_with(definition), _settings(raw_root))

    with pytest.raises(DatasetFileNotFoundError):
        manager.inspect("sample_dataset")


def test_inspection_does_not_modify_the_raw_file(tmp_path):
    raw_root = tmp_path / "raw"
    path = _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    manager.inspect("sample_dataset", mode=InspectionMode.FULL, fingerprint=True)

    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_raw_root_write_guard_is_still_applicable_to_inspection_outputs(tmp_path):
    """The service produces no files; any future write must be blocked (see paths)."""

    from backend.app.dataset_manager.paths import ensure_not_raw_data_root

    raw_root = tmp_path / "raw"
    with pytest.raises(RawDataWriteBlockedError):
        ensure_not_raw_data_root(raw_root / "sample_dataset" / "out.parquet", [raw_root])


def test_settings_reject_overlapping_roots_at_construction(tmp_path):
    from backend.app.dataset_manager.errors import SettingsInvalidError

    with pytest.raises(SettingsInvalidError):
        DatasetManagerSettings(
            raw_root=tmp_path / "data",
            processed_root=tmp_path / "data" / "processed",
        )

    with pytest.raises(SettingsInvalidError):
        DatasetManagerSettings(
            raw_root=tmp_path / "data",
            processed_root=tmp_path / "data",
        )


# -- helpers ----------------------------------------------------------------


def _registry_with(definition: DatasetDefinition):
    from backend.app.dataset_manager.registry.registry import DatasetRegistry

    return DatasetRegistry([definition])


# -- C-2: inspection mode normalisation ------------------------------------


@pytest.mark.parametrize("mode", [InspectionMode.SAMPLED, "sampled"])
def test_sampled_mode_accepts_enum_and_string(tmp_path, mode):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    result = manager.inspect("sample_dataset", mode=mode)

    assert result.mode is InspectionMode.SAMPLED
    assert result.row_count_status is RowCountStatus.ESTIMATED


@pytest.mark.parametrize("mode", [InspectionMode.FULL, "full"])
def test_full_mode_accepts_enum_and_string(tmp_path, mode):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    result = manager.inspect("sample_dataset", mode=mode)

    assert result.mode is InspectionMode.FULL
    assert result.row_count_status is RowCountStatus.EXACT
    assert result.row_count == 4


@pytest.mark.parametrize("bad_mode", ["FULL", "bogus", "", 1, None])
def test_invalid_mode_raises_value_error(tmp_path, bad_mode):
    raw_root = tmp_path / "raw"
    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    with pytest.raises(ValueError):
        manager.inspect("sample_dataset", mode=bad_mode)


def test_string_full_mode_does_not_silently_degrade(tmp_path):
    """Regression: 'full' as a string previously reported estimates as full."""

    raw_root = tmp_path / "raw"
    path = raw_root / "sample_dataset" / "simple.csv"
    path.parent.mkdir(parents=True)
    path.write_text(
        "timestamp,load,region\n"
        + "".join(f"2020-01-01T{i:02d}:00:00Z,{i},DE\n" for i in range(24)),
        encoding="utf-8",
    )
    definition = _definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target"},
        ],
        time={"column": "timestamp", "format": "%Y-%m-%dT%H:%M:%SZ"},
    )
    manager = DatasetManager(_registry_with(definition), _settings(raw_root))

    result = manager.inspect("sample_dataset", mode="full")

    assert result.mode is InspectionMode.FULL
    assert result.row_count == 24
    assert result.row_count_status is RowCountStatus.EXACT
    assert result.time.statistics_status is StatisticsStatus.EXACT
    # The reported mode and the observed behaviour now agree by construction.
    assert (result.mode is InspectionMode.FULL) == (
        result.row_count_status is RowCountStatus.EXACT
    )


# -- C-3: registry warnings surfaced through inspect() ---------------------


def test_inspect_includes_definition_warnings(tmp_path):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    result = manager.inspect("sample_dataset")
    codes = {issue.code for issue in result.issues}

    assert IssueCode.LICENCE_UNVERIFIED in codes
    assert IssueCode.SOURCE_URL_MISSING in codes
    assert IssueCode.VERIFICATION_PENDING in codes


def test_inspect_merges_warnings_without_duplicates(tmp_path):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    result = manager.inspect("sample_dataset", mode="full")
    keys = [
        (issue.code, issue.severity, issue.field, issue.column, issue.message)
        for issue in result.issues
    ]

    assert len(keys) == len(set(keys)), "duplicate issues must be merged"
    # ROLES_UNRESOLVED is produced by both the definition check and inspection.
    roles = [issue for issue in result.issues if issue.code is IssueCode.ROLES_UNRESOLVED]
    assert len(roles) == 1


def test_verified_licence_produces_no_licence_warning(tmp_path):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    definition = _definition(
        source={"provider": "Example Provider", "url": "https://example.org", "licence": "CC0-1.0"},
        verification={
            "source.licence": "verified",
            "source.url": "verified",
            "source.provider": "verified",
            "source.acquired_version": "verified",
            "layout": "verified",
            "format": "verified",
            "parsing": "verified",
            "columns": "verified",
            "time": "verified",
        },
    )
    manager = DatasetManager(_registry_with(definition), _settings(raw_root))

    codes = {issue.code for issue in manager.inspect("sample_dataset").issues}

    assert IssueCode.LICENCE_UNVERIFIED not in codes
    assert IssueCode.VERIFICATION_PENDING not in codes


# -- C-4: symlinked dataset directory --------------------------------------


def test_symlinked_dataset_directory_escape_is_rejected(tmp_path):
    raw_root = tmp_path / "raw"
    raw_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "simple.csv").write_text(
        "timestamp,load,region\n2020-01-01T00:00:00Z,1,DE\n", encoding="utf-8"
    )
    try:
        (raw_root / "sample_dataset").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not permitted in this environment")

    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    with pytest.raises(DatasetRootEscapeError):
        manager.inspect("sample_dataset")
    with pytest.raises(DatasetRootEscapeError):
        manager.resolve_artifact("sample_dataset")


def test_symlinked_dataset_directory_inside_root_is_allowed(tmp_path):
    raw_root = tmp_path / "raw"
    (raw_root / "real_store").mkdir(parents=True)
    (raw_root / "real_store" / "simple.csv").write_text(
        "timestamp,load,region\n2020-01-01T00:00:00Z,1,DE\n", encoding="utf-8"
    )
    try:
        (raw_root / "sample_dataset").symlink_to(raw_root / "real_store")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not permitted in this environment")

    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    artifact = manager.resolve_artifact("sample_dataset")

    assert artifact.name == "simple.csv"
    assert str(artifact).startswith(str((raw_root / "real_store").resolve()))


# -- M-6: layout ambiguity --------------------------------------------------


def test_ambiguous_glob_raises_layout_ambiguous(tmp_path):
    raw_root = tmp_path / "raw"
    for name in ("a.csv", "b.csv"):
        _place_fixture(raw_root, "sample_dataset", "simple.csv", name)
    definition = _definition(layout={"pattern": "*.csv"})
    manager = DatasetManager(_registry_with(definition), _settings(raw_root))

    with pytest.raises(LayoutAmbiguousError) as excinfo:
        manager.resolve_artifact("sample_dataset")

    assert sorted(excinfo.value.details["matches"]) == ["a.csv", "b.csv"]
    assert excinfo.value.error_code.value == "LAYOUT_AMBIGUOUS"


# -- H-3: unparseable timestamps -------------------------------------------


def test_unparseable_timestamps_are_reported(tmp_path):
    raw_root = tmp_path / "raw"
    path = raw_root / "sample_dataset" / "bad.csv"
    path.parent.mkdir(parents=True)
    path.write_text(
        "timestamp,load,region\n"
        "not-a-date,1,DE\n"
        "2020-01-01T01:00:00Z,2,DE\n"
        "also-bad,3,DE\n",
        encoding="utf-8",
    )
    manager = DatasetManager(
        _registry_with(_custom_file_definition()), _settings(raw_root)
    )

    result = manager.inspect("sample_dataset", mode="full")
    issues = [i for i in result.issues if i.code is IssueCode.TIME_PARSE_FAILED]

    assert len(issues) == 1
    assert issues[0].severity is IssueSeverity.ERROR
    assert issues[0].details["unparseable_count"] == 2
    assert issues[0].details["row_numbers"] == [1, 3]
    assert result.time.unparseable_count == 2
    assert result.time.duplicate_detection is DuplicateDetectionStatus.UNAVAILABLE


def test_parseable_timestamps_emit_no_parse_issue(tmp_path):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    result = manager.inspect("sample_dataset", mode="full")

    assert not any(i.code is IssueCode.TIME_PARSE_FAILED for i in result.issues)
    assert result.time.unparseable_count == 0


# -- H-4: chronological ordering -------------------------------------------


def test_out_of_order_timestamps_violate_declared_ordering(tmp_path):
    raw_root = tmp_path / "raw"
    path = raw_root / "sample_dataset" / "ooo.csv"
    path.parent.mkdir(parents=True)
    path.write_text(
        "timestamp,load,region\n"
        "2020-01-01T03:00:00Z,3,DE\n"
        "2020-01-01T01:00:00Z,1,DE\n"
        "2020-01-01T02:00:00Z,2,DE\n",
        encoding="utf-8",
    )
    manager = DatasetManager(
        _registry_with(
            _custom_file_definition(
                time={
                    "column": "timestamp",
                    "format": "%Y-%m-%dT%H:%M:%SZ",
                    "ordering": "ascending",
                }
            )
        ),
        _settings(raw_root),
    )

    result = manager.inspect("sample_dataset", mode="full")
    violations = [
        i for i in result.issues if i.code is IssueCode.CHRONOLOGY_ORDER_VIOLATION
    ]

    assert len(violations) == 1
    assert violations[0].severity is IssueSeverity.ERROR
    assert result.time.monotonic_increasing is False


def test_ascending_order_with_unspecified_ordering_does_not_flag(tmp_path):
    raw_root = tmp_path / "raw"
    path = raw_root / "sample_dataset" / "ooo.csv"
    path.parent.mkdir(parents=True)
    path.write_text(
        "timestamp,load,region\n2020-01-01T03:00:00Z,3,DE\n2020-01-01T01:00:00Z,1,DE\n",
        encoding="utf-8",
    )
    manager = DatasetManager(
        _registry_with(_custom_file_definition()), _settings(raw_root)
    )

    result = manager.inspect("sample_dataset", mode="full")

    assert not any(
        i.code is IssueCode.CHRONOLOGY_ORDER_VIOLATION for i in result.issues
    )
    assert result.time.declared_ordering is ChronologyOrder.UNSPECIFIED


# -- H-5: declared dtype validation ----------------------------------------


def test_declared_dtype_mismatch_is_reported(tmp_path):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    definition = _definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target", "dtype": "float64"},
            {"name": "region", "role": "feature", "dtype": "int64"},  # actually text
        ],
        time={"column": "timestamp", "format": "%Y-%m-%dT%H:%M:%SZ"},
    )  # layout stays simple.csv, which is what _place_fixture writes
    manager = DatasetManager(_registry_with(definition), _settings(raw_root))

    result = manager.inspect("sample_dataset")
    mismatches = [
        i for i in result.issues if i.code is IssueCode.DECLARED_DTYPE_MISMATCH
    ]

    assert len(mismatches) == 1
    details = mismatches[0].details["mismatches"]
    assert [item["column"] for item in details] == ["region"]
    assert details[0]["declared"] == "int64"
    # pandas reports text columns as "object" or "str" depending on version.
    assert details[0]["inferred"] in {"object", "str"}
    region = next(c for c in result.columns if c.name == "region")
    assert region.declared_dtype_matches is False
    assert region.dtype_status is StatisticsStatus.SAMPLED


def test_declared_dtype_match_is_silent(tmp_path):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    definition = _definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target", "dtype": "float64"},
        ],
        time={"column": "timestamp", "format": "%Y-%m-%dT%H:%M:%SZ"},
    )
    manager = DatasetManager(_registry_with(definition), _settings(raw_root))

    result = manager.inspect("sample_dataset")
    load = next(c for c in result.columns if c.name == "load")

    assert load.declared_dtype_matches is True
    assert not any(
        i.code is IssueCode.DECLARED_DTYPE_MISMATCH for i in result.issues
    )


@pytest.mark.parametrize(
    ("declared", "inferred", "expected"),
    [
        ("float64", "float64", True),
        ("float64", "float32", True),
        ("int64", "int32", True),
        ("int64", "float64", False),
        ("datetime64[ns]", "datetime64[ns]", True),
        ("datetime64[ns]", "object", False),
        ("object", "object", True),
        (None, "float64", None),
        ("float64", None, None),
    ],
)
def test_dtype_compatibility_rules(declared, inferred, expected):
    from backend.app.dataset_manager.inspect import dtypes_are_compatible

    assert dtypes_are_compatible(declared, inferred) is expected


# -- H-6: bounded duplicate detection --------------------------------------


def test_duplicate_detection_is_bounded_and_reported(tmp_path):
    raw_root = tmp_path / "raw"
    path = raw_root / "sample_dataset" / "dup.csv"
    path.parent.mkdir(parents=True)
    rows = ["timestamp,load,region"]
    # 1 -> 2 -> 1 is non-monotonic, so exactness cannot be claimed.
    for ts in ["00", "01", "00"]:
        rows.append(f"2020-01-01T{ts}:00:00Z,1,DE")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    definition = _definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target"},
        ],
        time={"column": "timestamp", "format": "%Y-%m-%dT%H:%M:%SZ"},
    )
    manager = DatasetManager(
        _registry_with(_custom_file_definition()),
        _settings(raw_root, duplicate_window=10),
    )

    result = manager.inspect("sample_dataset", mode="full")
    warnings = [
        i for i in result.issues if i.code is IssueCode.WINDOWED_DUPLICATE_DETECTION
    ]

    assert result.time.duplicate_detection is DuplicateDetectionStatus.WINDOWED
    assert result.time.duplicate_count == 1
    assert result.time.duplicate_window == 10
    assert len(warnings) == 1
    assert warnings[0].severity is IssueSeverity.WARNING


def test_monotonic_input_gives_exact_duplicate_detection(tmp_path):
    raw_root = tmp_path / "raw"
    path = raw_root / "sample_dataset" / "mono.csv"
    path.parent.mkdir(parents=True)
    rows = ["timestamp,load,region"]
    for ts in ["00", "01", "01", "02"]:
        rows.append(f"2020-01-01T{ts}:00:00Z,1,DE")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    manager = DatasetManager(
        _registry_with(_custom_file_definition()), _settings(raw_root)
    )

    result = manager.inspect("sample_dataset", mode="full")

    assert result.time.monotonic_increasing is True
    assert result.time.duplicate_count == 1
    assert result.time.duplicate_detection is DuplicateDetectionStatus.EXACT


def test_sampled_mode_labels_duplicate_detection_as_sampled(tmp_path):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    result = manager.inspect("sample_dataset")

    assert result.time.duplicate_detection is DuplicateDetectionStatus.SAMPLED


# -- H-7: exact missing-value counts in FULL mode --------------------------


def test_full_mode_produces_exact_missing_counts(tmp_path):
    raw_root = tmp_path / "raw"
    path = raw_root / "sample_dataset" / "missing.csv"
    path.parent.mkdir(parents=True)
    rows = ["timestamp,load,region"]
    for i in range(50):
        value = "NA" if i % 5 == 0 else str(i)
        rows.append(f"2020-01-01T{i % 24:02d}:00:00Z,{value},DE")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    manager = DatasetManager(
        _registry_with(_custom_file_definition()), _settings(raw_root)
    )

    sampled = manager.inspect("sample_dataset")
    full = manager.inspect("sample_dataset", mode="full")

    assert sampled.missing.statistics_status is StatisticsStatus.SAMPLED
    assert full.missing.statistics_status is StatisticsStatus.EXACT
    assert full.missing.columns["load"] == 10
    assert full.missing.rows_with_any_missing == 10


# -- M-7 / M-20: projection semantics --------------------------------------


def test_projection_does_not_substitute_provider_for_url(tmp_path):
    definition = _definition()  # no url declared
    manager = DatasetManager(_registry_with(definition), _settings(Path("/tmp/raw")))

    metadata = manager.to_metadata(definition)

    assert metadata.source is None, "a provider name must never fill the source URL"


def test_projection_uses_url_when_present(tmp_path):
    definition = _definition(source={"provider": "P", "url": "https://example.org/data"})
    manager = DatasetManager(_registry_with(definition), _settings(Path("/tmp/raw")))

    assert manager.to_metadata(definition).source == "https://example.org/data"


def test_full_mode_projects_exact_sample_count(tmp_path):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    definition = _definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target"},
        ],
        time={"column": "timestamp", "format": "%Y-%m-%dT%H:%M:%SZ"},
    )
    manager = DatasetManager(_registry_with(definition), _settings(raw_root))

    _, metadata = manager.inspect_and_project("sample_dataset", mode="full")

    assert metadata.sample_count == 4


def test_file_location_is_relative_to_raw_root(tmp_path):
    raw_root = tmp_path / "raw"
    _place_fixture(raw_root, "sample_dataset", "simple.csv", "simple.csv")
    manager = DatasetManager(_registry_with(_definition()), _settings(raw_root))

    result = manager.inspect("sample_dataset")

    assert result.file_location == "sample_dataset/simple.csv"
    assert not Path(result.file_location).is_absolute()


# -- H-6 (correction): exact duplicate counting for repeated runs -------------


def _write_time_series(
    tmp_path, timestamps: list[str], *, name: str = "series.csv"
) -> tuple[Path, "DatasetDefinition"]:
    """Write a single time column CSV and return its path and a matching definition."""

    raw_root = tmp_path / "raw"
    path = raw_root / "sample_dataset" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = ["timestamp,load"] + [f"{value},1" for value in timestamps]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    definition = _definition(
        layout={"pattern": name},
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "load", "role": "target"},
        ],
    )
    return path, definition


def _ascending_definition(**overrides) -> DatasetDefinition:
    payload = {
        "time": {
            "column": "timestamp",
            "format": "%Y-%m-%dT%H:%M:%SZ",
            "ordering": "ascending",
        }
    }
    payload.update(overrides)
    return _definition(**payload)


def _inspect_series(tmp_path, timestamps, *, window: int, definition=None, **settings):
    raw_root = tmp_path / "raw"
    _, base_definition = _write_time_series(tmp_path, timestamps)
    definition = definition or _ascending_definition(
        layout=base_definition.layout.model_dump(),
        columns=[column.model_dump() for column in base_definition.columns],
    )
    manager = DatasetManager(
        _registry_with(definition),
        _settings(raw_root, duplicate_window=window, **settings),
    )
    return manager.inspect("sample_dataset", mode="full")


#: ``[0, 0, 0]`` with ``duplicate_window=1`` used to report 1 duplicate, because a
#: run longer than the window falls out of the bounded set. A run of length N must
#: always contribute N - 1 duplicates.
def test_three_identical_timestamps_with_window_one_count_two(tmp_path):
    result = _inspect_series(
        tmp_path, ["2020-01-01T00:00:00Z"] * 3, window=1
    )

    assert result.time.duplicate_count == 2
    assert result.time.duplicate_detection is DuplicateDetectionStatus.EXACT


def test_five_identical_timestamps_with_window_one_count_four(tmp_path):
    result = _inspect_series(
        tmp_path, ["2020-01-01T00:00:00Z"] * 5, window=1
    )

    assert result.time.duplicate_count == 4
    assert result.time.duplicate_detection is DuplicateDetectionStatus.EXACT


def test_five_identical_timestamps_with_window_two_count_four(tmp_path):
    result = _inspect_series(
        tmp_path, ["2020-01-01T00:00:00Z"] * 5, window=2
    )

    assert result.time.duplicate_count == 4
    assert result.time.duplicate_detection is DuplicateDetectionStatus.EXACT


def test_repeated_run_crossing_chunk_boundaries_is_counted_exactly(tmp_path):
    """A run spanning many chunks must still yield N - 1, not one per chunk."""

    run_length = 3000
    timestamps = ["2020-01-01T00:00:00Z"] * run_length

    result = _inspect_series(
        tmp_path, timestamps, window=1, inspection_chunk_size=256
    )

    assert result.time.duplicate_count == run_length - 1
    assert result.time.duplicate_detection is DuplicateDetectionStatus.EXACT


def test_repeated_run_exceeding_window_is_not_undercounted(tmp_path):
    """A run longer than the window must still be counted in full.

    Non-monotonic input forces the bounded path, where the old plain set forgot a
    value as soon as it was evicted from the deque and lost the remaining repeats.
    """

    timestamps = [
        "2020-01-01T00:00:05Z",
        "2020-01-01T00:00:00Z",  # decrease: forces windowed detection
        "2020-01-01T00:00:00Z",
        "2020-01-01T00:00:00Z",
        "2020-01-01T00:00:00Z",
        "2020-01-01T00:00:00Z",  # four repeats of 00:00:00
    ]

    result = _inspect_series(tmp_path, timestamps, window=2)

    assert result.time.monotonic_increasing is False
    assert result.time.duplicate_detection is DuplicateDetectionStatus.WINDOWED
    assert result.time.duplicate_count == 4


def test_chronology_violation_never_leaves_an_exact_claim(tmp_path):
    """Monotonicity observed over an initially monotonic file must not survive.

    An implementation that counts adjacent repeats without re-checking
    monotonicity would still label this ``EXACT``. The trailing run also exceeds
    the window, so the windowed count must stay complete as well.
    """

    timestamps = [
        "2020-01-01T00:00:01Z",
        "2020-01-01T00:00:02Z",
        "2020-01-01T00:00:03Z",
        "2020-01-01T00:00:00Z",  # goes backwards
        "2020-01-01T00:00:00Z",
        "2020-01-01T00:00:00Z",
        "2020-01-01T00:00:00Z",
        "2020-01-01T00:00:00Z",  # four repeats, run outweighs the window
    ]

    result = _inspect_series(tmp_path, timestamps, window=2)

    assert result.time.monotonic_increasing is False
    assert result.time.duplicate_detection is not DuplicateDetectionStatus.EXACT
    assert result.time.duplicate_detection is DuplicateDetectionStatus.WINDOWED
    assert result.time.duplicate_count == 4
    assert result.time.duplicate_window == 2
    blocked = [
        issue
        for issue in result.issues
        if issue.code is IssueCode.CHRONOLOGY_ORDER_VIOLATION
    ]
    assert len(blocked) == 1


def test_non_monotonic_input_keeps_truthful_windowed_status(tmp_path):
    """1 -> 2 -> 1 is non-monotonic, so an exact global count is not claimed."""

    timestamps = [
        "2020-01-01T00:00:01Z",
        "2020-01-01T00:00:02Z",
        "2020-01-01T00:00:01Z",
    ]

    result = _inspect_series(tmp_path, timestamps, window=10)

    assert result.time.duplicate_detection is DuplicateDetectionStatus.WINDOWED
    assert result.time.duplicate_count == 1
    assert result.time.duplicate_window == 10
    warnings = [
        issue
        for issue in result.issues
        if issue.code is IssueCode.WINDOWED_DUPLICATE_DETECTION
    ]
    assert len(warnings) == 1
    assert warnings[0].details["count_semantics"] == "windowed"
    assert warnings[0].details["reported_count"] == result.time.duplicate_count


def test_missing_timestamps_make_duplicate_detection_unavailable(tmp_path):
    timestamps = ["2020-01-01T00:00:00Z", "not-a-date", "2020-01-01T00:00:00Z"]

    result = _inspect_series(tmp_path, timestamps, window=10)

    assert result.time.duplicate_detection is DuplicateDetectionStatus.UNAVAILABLE
    assert result.time.duplicate_count is None


# -- H-3 (correction): the reported row-number cap is global ------------------


def test_unparseable_row_numbers_are_capped_globally_across_chunks(tmp_path):
    """The cap applies to the whole result, not once per processing chunk.

    With a per-chunk cap the earlier implementation returned one full batch of 20
    row numbers for every chunk, so a two-chunk file reported 40.
    """

    bad_rows = 2000
    rows = ["timestamp,load"]
    rows.extend("not-a-date,1" for _ in range(bad_rows))
    rows.append("2020-01-01T00:00:05Z,1")

    raw_root = tmp_path / "raw"
    path = raw_root / "sample_dataset" / "bad.csv"
    path.parent.mkdir(parents=True)
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    manager = DatasetManager(
        _registry_with(_custom_file_definition()),
        _settings(raw_root, inspection_chunk_size=1024),
    )

    result = manager.inspect("sample_dataset", mode="full")
    issues = [i for i in result.issues if i.code is IssueCode.TIME_PARSE_FAILED]

    assert len(issues) == 1
    details = issues[0].details
    # The count stays exact no matter how many row numbers are withheld.
    assert details["unparseable_count"] == bad_rows
    assert result.time.unparseable_count == bad_rows
    # The reported list never exceeds the documented cap ...
    assert len(details["row_numbers"]) == 20
    # ... and holds the earliest offending data rows, 1-based.
    assert details["row_numbers"] == list(range(1, 21))
