"""Tests for registry definitions, loading, lookup and verification warnings."""

from pathlib import Path

import pytest
import yaml

from backend.app.dataset_manager.errors import (
    DatasetNotFoundError,
    DefinitionInvalidError,
    DefinitionsDirectoryNotFoundError,
    DuplicateDatasetIdError,
    IssueCode,
    IssueSeverity,
    UnsupportedDomainError,
)
from backend.app.dataset_manager.registry.loader import (
    check_definition,
    load_definition_file,
    load_definitions,
)
from backend.app.dataset_manager.registry.models import (
    DatasetDefinition,
    DatasetSource,
    FileLayout,
)
from backend.app.dataset_manager.registry.registry import DatasetRegistry
from backend.app.dataset_manager.vocabulary import (
    ColumnRole,
    DatasetDomain,
    DatasetFormat,
    DelimiterStyle,
    VerificationStatus,
)

DEFINITIONS_ROOT = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "dataset_manager"
    / "registry"
    / "definitions"
)


def _minimal_definition(**overrides) -> dict:
    payload = {
        "dataset_id": "sample_dataset",
        "display_name": "Sample Dataset",
        "domain": "energy",
        "source": {"provider": "Example Provider"},
        "layout": {"pattern": "sample.csv"},
        "format": "csv",
        "columns": [{"name": "timestamp", "role": "timestamp", "required": True}],
        "time": {"column": "timestamp"},
    }
    payload.update(overrides)
    return payload


def _write_yaml(directory: Path, name: str, payload: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return path


# -- the shipped registry ---------------------------------------------------


def test_shipped_definitions_load_and_catalog_is_exact():
    registry = DatasetRegistry.from_directory(DEFINITIONS_ROOT)

    assert registry.dataset_ids() == [
        "beijing_pm25",
        "jena_climate",
        "opsd_time_series",
        "usgs_daily_streamflow",
    ]
    assert len(registry) == 4


def test_shipped_definitions_use_documented_domains():
    registry = DatasetRegistry.from_directory(DEFINITIONS_ROOT)

    assert [d.dataset_id for d in registry.by_domain("energy")] == ["opsd_time_series"]
    assert [d.dataset_id for d in registry.by_domain("weather_climate")] == ["jena_climate"]
    assert [d.dataset_id for d in registry.by_domain("water")] == ["usgs_daily_streamflow"]
    assert [d.dataset_id for d in registry.by_domain(DatasetDomain.POLLUTION)] == [
        "beijing_pm25"
    ]


def test_shipped_definitions_are_usable_but_warn_about_unverified_licence():
    registry = DatasetRegistry.from_directory(DEFINITIONS_ROOT)

    for definition in registry.all():
        assert definition.format is DatasetFormat.CSV or definition.format is DatasetFormat.TXT
        assert definition.format_supported
        # Honest state: nothing about these datasets has been human-verified yet.
        assert definition.pending_verification_fields, definition.dataset_id
        issues = check_definition(definition)
        codes = {issue.code for issue in issues}
        assert IssueCode.LICENCE_UNVERIFIED in codes
        assert not any(issue.severity is IssueSeverity.ERROR for issue in issues)


def test_shipped_definitions_do_not_claim_feature_or_target_roles():
    registry = DatasetRegistry.from_directory(DEFINITIONS_ROOT)

    for definition in registry.all():
        assert definition.feature_columns == []
        assert definition.target_columns == []
        assert definition.role_resolution_status.value == "unresolved"


# -- strictness -------------------------------------------------------------


def test_unknown_domain_is_rejected(tmp_path):
    payload = _minimal_definition(domain="astrology")
    path = _write_yaml(tmp_path, "sample_dataset.yaml", payload)

    with pytest.raises(DefinitionInvalidError) as excinfo:
        load_definition_file(path)
    assert "domain" in str(excinfo.value.details["errors"])


def test_unknown_keys_are_rejected(tmp_path):
    payload = _minimal_definition()
    payload["unexpected_key"] = "value"
    path = _write_yaml(tmp_path, "sample_dataset.yaml", payload)

    with pytest.raises(DefinitionInvalidError):
        load_definition_file(path)


def test_filename_must_match_dataset_id(tmp_path):
    path = _write_yaml(tmp_path, "mismatched.yaml", _minimal_definition())

    with pytest.raises(DefinitionInvalidError) as excinfo:
        load_definition_file(path)
    assert excinfo.value.details["filename_stem"] == "mismatched"


def test_time_column_must_be_declared_as_timestamp(tmp_path):
    payload = _minimal_definition(
        columns=[{"name": "ts", "role": "feature"}],
        time={"column": "ts"},
    )
    path = _write_yaml(tmp_path, "sample_dataset.yaml", payload)

    with pytest.raises(DefinitionInvalidError):
        load_definition_file(path)


def test_duplicate_column_names_are_rejected(tmp_path):
    payload = _minimal_definition(
        columns=[
            {"name": "timestamp", "role": "timestamp", "required": True},
            {"name": "timestamp", "role": "feature"},
        ]
    )
    path = _write_yaml(tmp_path, "sample_dataset.yaml", payload)

    with pytest.raises(DefinitionInvalidError):
        load_definition_file(path)


def test_verification_rejects_unknown_field_paths(tmp_path):
    payload = _minimal_definition(verification={"source.bogus": "verified"})
    path = _write_yaml(tmp_path, "sample_dataset.yaml", payload)

    with pytest.raises(DefinitionInvalidError):
        load_definition_file(path)


def test_definition_filename_is_not_required_for_directory_glob(tmp_path):
    _write_yaml(tmp_path, "sample_dataset.yaml", _minimal_definition())
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")

    definitions = load_definitions(tmp_path)

    assert [d.dataset_id for d in definitions] == ["sample_dataset"]


def test_duplicate_dataset_ids_across_files_are_rejected(tmp_path):
    _write_yaml(tmp_path, "sample_dataset.yaml", _minimal_definition())
    nested = tmp_path / "nested"
    _write_yaml(nested, "sample_dataset.yaml", _minimal_definition())

    with pytest.raises(DuplicateDatasetIdError) as excinfo:
        load_definitions(tmp_path)
    assert "sample_dataset" in excinfo.value.details["duplicates"]


def test_missing_definitions_directory_raises(tmp_path):
    with pytest.raises(DefinitionsDirectoryNotFoundError):
        load_definitions(tmp_path / "does-not-exist")


def test_absolute_layout_pattern_is_rejected():
    with pytest.raises(ValueError):
        FileLayout(kind="single_file", pattern="/etc/passwd")


def test_traversal_layout_pattern_is_rejected():
    with pytest.raises(ValueError):
        FileLayout(kind="single_file", pattern="../escape.csv")


# -- licence handling -------------------------------------------------------


def test_unknown_licence_is_a_warning_not_a_failure(tmp_path):
    path = _write_yaml(tmp_path, "sample_dataset.yaml", _minimal_definition())
    definition = load_definition_file(path)

    assert definition.source.licence is None
    issues = check_definition(definition)
    licence_issues = [i for i in issues if i.code is IssueCode.LICENCE_UNVERIFIED]

    assert len(licence_issues) == 1
    assert licence_issues[0].severity is IssueSeverity.WARNING
    assert licence_issues[0].field == "source.licence"


def test_known_licence_produces_no_licence_warning():
    definition = DatasetDefinition.model_validate(
        _minimal_definition(
            source={"provider": "Example Provider", "licence": "CC-BY-4.0"}
        )
    )

    issues = check_definition(definition)

    assert IssueCode.LICENCE_UNVERIFIED not in {issue.code for issue in issues}


def test_absent_verification_entries_are_treated_as_pending():
    definition = DatasetDefinition.model_validate(_minimal_definition())

    assert definition.verification == {}
    assert definition.pending_verification_fields
    assert not definition.is_verified("source.licence")


def test_marked_verification_is_respected():
    payload = _minimal_definition(verification={"source.licence": "verified"})
    definition = DatasetDefinition.model_validate(payload)

    assert definition.is_verified("source.licence")
    assert "source.licence" not in definition.pending_verification_fields


# -- lookup behaviour -------------------------------------------------------


def test_lookup_by_id_and_missing_id(tmp_path):
    _write_yaml(tmp_path, "sample_dataset.yaml", _minimal_definition())
    registry = DatasetRegistry.from_directory(tmp_path)

    assert registry.get("sample_dataset").dataset_id == "sample_dataset"
    assert registry.contains("sample_dataset")
    assert "sample_dataset" in registry
    assert registry.get_or_none("absent") is None

    with pytest.raises(DatasetNotFoundError) as excinfo:
        registry.get("absent")
    assert excinfo.value.details["available"] == ["sample_dataset"]


def test_lookup_by_unknown_domain_raises(tmp_path):
    _write_yaml(tmp_path, "sample_dataset.yaml", _minimal_definition())
    registry = DatasetRegistry.from_directory(tmp_path)

    with pytest.raises(UnsupportedDomainError):
        registry.by_domain("astrology")


# -- model behaviour --------------------------------------------------------


def test_source_licence_known_flag():
    assert DatasetSource(provider="p").licence_known is False
    assert DatasetSource(provider="p", licence="  ").licence_known is False
    assert DatasetSource(provider="p", licence="CC0-1.0").licence_known is True


def test_delimiter_tokens_resolve_to_literal_characters():
    from backend.app.dataset_manager.registry.models import ParsingSpec

    assert ParsingSpec(delimiter="tab").delimiter is DelimiterStyle.TAB
    assert ParsingSpec(delimiter=";").delimiter is DelimiterStyle.SEMICOLON
    assert ParsingSpec(delimiter=None).delimiter is None


def test_role_helpers_reflect_declared_columns():
    definition = DatasetDefinition.model_validate(
        _minimal_definition(
            columns=[
                {"name": "timestamp", "role": "timestamp", "required": True},
                {"name": "load", "role": "target", "required": True},
                {"name": "temp", "role": "feature"},
                {"name": "site", "role": "entity"},
            ]
        )
    )

    assert definition.target_columns == ["load"]
    assert definition.feature_columns == ["temp"]
    assert definition.required_columns == ["timestamp", "load"]
    assert definition.timestamp_column == "timestamp"
    assert definition.role_resolution_status.value == "resolved"


def test_verification_status_values_are_closed():
    assert {member.value for member in VerificationStatus} == {"verified", "pending"}


def test_column_role_unresolved_is_a_valid_declared_role():
    definition = DatasetDefinition.model_validate(
        _minimal_definition(
            columns=[
                {"name": "timestamp", "role": "timestamp", "required": True},
                {"name": "mystery", "role": "unresolved"},
            ]
        )
    )

    assert definition.columns[1].role is ColumnRole.UNRESOLVED
