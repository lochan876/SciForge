"""Dataset Manager integration and gate tests (Phase B).

These verify that the Execution Engine consumes Phase A through its public
interface only, that warnings stay visible, that ERROR-severity issues block, and
that mock orchestration is never confused with training readiness.
"""

import pytest

from backend.app.execution_engine import (
    ExecutionSettings,
    ExperimentExecutor,
    RequirementError,
    parse_requirement,
    parse_requirements,
)
from backend.app.execution_engine.dataset_gate import evaluate
from backend.app.execution_engine.requirements import ALLOWED_REQUIREMENT_KEYS

from backend.tests.test_execution_engine_orchestration import (
    BROKEN_CSV,
    HEALTHY_CSV,
    _spec,
    _workspace,
)


# -- R-2: requirement parsing (provisional contract) ------------------------


def test_minimal_requirement_only_needs_dataset_id():
    requirement = parse_requirement({"dataset_id": "opsd_time_series"})

    assert requirement.dataset_id == "opsd_time_series"
    assert requirement.role == "primary"
    assert requirement.feature_columns == []
    assert requirement.target_columns == []


def test_full_requirement_parses_every_provisional_field():
    requirement = parse_requirement(
        {
            "dataset_id": "opsd_time_series",
            "role": "auxiliary",
            "split": "train",
            "feature_columns": ["load"],
            "target_columns": ["load"],
            "required_columns": ["utc_timestamp"],
            "constraints": {"min_rows": 1000},
            "notes": "primary series",
        }
    )

    assert requirement.role == "auxiliary"
    assert requirement.split == "train"
    assert requirement.feature_columns == ["load"]
    assert requirement.constraints == {"min_rows": 1000}


def test_unknown_requirement_keys_are_rejected_loudly():
    """The provisional contract must not be silently extended."""

    with pytest.raises(RequirementError) as excinfo:
        parse_requirement({"dataset_id": "ds", "feature_cols": ["x"]})

    assert "feature_cols" in str(excinfo.value.details["unknown_keys"])


def test_requirement_without_dataset_id_is_rejected():
    with pytest.raises(RequirementError):
        parse_requirement({"role": "primary"})


def test_requirement_with_unknown_role_is_rejected():
    with pytest.raises(RequirementError):
        parse_requirement({"dataset_id": "ds", "role": "tertiary"})


def test_empty_requirement_list_is_legal():
    assert parse_requirements([]) == []
    assert parse_requirements(None) == []


def test_allowed_key_set_is_documented_and_closed():
    assert ALLOWED_REQUIREMENT_KEYS == {
        "dataset_id",
        "role",
        "split",
        "feature_columns",
        "target_columns",
        "required_columns",
        "constraints",
        "notes",
    }


# -- the gate ---------------------------------------------------------------


def test_gate_passes_with_only_warnings():
    from backend.app.dataset_manager.errors import (
        IssueCode,
        IssueSeverity,
        ValidationIssue,
    )

    issues = [
        ValidationIssue(
            code=IssueCode.LICENCE_UNVERIFIED,
            severity=IssueSeverity.WARNING,
            message="licence unverified",
        )
    ]

    decision = evaluate(
        dataset_id="ds",
        issues=issues,
        feature_columns=["f"],
        target_columns=["t"],
    )

    assert decision.gate_passed is True
    assert decision.orchestration_usable is True
    assert decision.roles_resolved is True
    assert decision.blocking_issues == []
    assert decision.deviations == ["dataset:ds:LICENCE_UNVERIFIED"]


def test_gate_blocks_on_any_error_severity_issue():
    from backend.app.dataset_manager.errors import (
        IssueCode,
        IssueSeverity,
        ValidationIssue,
    )

    issues = [
        ValidationIssue(
            code=IssueCode.TIME_PARSE_FAILED,
            severity=IssueSeverity.ERROR,
            message="2 timestamps unparseable",
            column="timestamp",
        )
    ]

    decision = evaluate(
        dataset_id="ds", issues=issues, feature_columns=["f"], target_columns=["t"]
    )

    assert decision.gate_passed is False
    assert decision.orchestration_usable is False
    assert len(decision.blocking_issues) == 1
    assert decision.blocking_issues[0].code.value == "TIME_PARSE_FAILED"


def test_gate_never_claims_training_readiness():
    """Even a fully resolved, clean dataset is not 'training ready' in Phase B."""

    decision = evaluate(
        dataset_id="ds", issues=[], feature_columns=["f"], target_columns=["t"]
    )

    assert decision.gate_passed is True
    assert decision.roles_resolved is True
    assert decision.training_ready is False


def test_unresolved_roles_are_recorded_but_do_not_block():
    decision = evaluate(
        dataset_id="ds", issues=[], feature_columns=[], target_columns=[]
    )

    assert decision.gate_passed is True
    assert decision.orchestration_usable is True
    assert decision.roles_resolved is False
    assert "roles:ds" in decision.deviations


# -- end-to-end dataset integration ----------------------------------------


def test_healthy_dataset_passes_and_warnings_become_deviations(tmp_path):
    manager, settings = _workspace(tmp_path)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(requirements=[{"dataset_id": "ds"}]), execution_id="run-ds-01"
    )

    assert result.status == "completed"
    assert len(result.dataset_metadata) == 1
    assert result.dataset_metadata[0].dataset_id == "ds"

    # Phase A warnings survive as greppable deviations.
    joined = " ".join(result.deviations)
    assert "LICENCE_UNVERIFIED" in joined
    assert "SOURCE_URL_MISSING" in joined
    assert "ROLES_UNRESOLVED" in joined


def test_dataset_metadata_carries_the_fingerprint_and_relative_location(tmp_path):
    manager, settings = _workspace(tmp_path)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(requirements=[{"dataset_id": "ds"}]), execution_id="run-ds-02"
    )

    metadata = result.dataset_metadata[0]
    assert metadata.fingerprint is not None
    assert metadata.fingerprint.startswith("sha256:")
    assert metadata.file_location == "ds/d.csv"
    assert not metadata.file_location.startswith("/")


def test_error_severity_dataset_is_rejected(tmp_path):
    manager, settings = _workspace(tmp_path, content=BROKEN_CSV)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(requirements=[{"dataset_id": "ds"}]), execution_id="run-ds-03"
    )

    assert result.status == "failed"
    assert result.error.error_code == "DATASET_VALIDATION_FAILED"
    assert result.runtime_seconds is None
    codes = [issue["code"] for issue in result.error.details["blocking_issues"]]
    assert "TIME_PARSE_FAILED" in codes


def test_rejected_dataset_leaves_no_workspace(tmp_path):
    manager, settings = _workspace(tmp_path, content=BROKEN_CSV)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(requirements=[{"dataset_id": "ds"}]), execution_id="run-ds-04"
    )

    assert result.status == "failed"
    assert not (settings.runs_root / "run-ds-04").exists()


def test_unregistered_dataset_is_rejected(tmp_path):
    manager, settings = _workspace(tmp_path)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(requirements=[{"dataset_id": "does_not_exist"}]),
        execution_id="run-ds-05",
    )

    assert result.status == "failed"
    assert result.error.error_code == "DATASET_NOT_REGISTERED"


def test_requirement_naming_an_absent_column_is_rejected(tmp_path):
    manager, settings = _workspace(tmp_path)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(
            requirements=[
                {"dataset_id": "ds", "feature_columns": ["not_in_the_file"]}
            ]
        ),
        execution_id="run-ds-06",
    )

    assert result.status == "failed"
    assert result.error.error_code == "REQUIREMENT_MALFORMED"
    assert "not_in_the_file" in str(result.error.details)


def test_declared_constraints_are_recorded_not_enforced(tmp_path):
    manager, settings = _workspace(tmp_path)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(
            requirements=[
                {
                    "dataset_id": "ds",
                    "constraints": {"min_rows": 1_000_000},
                }
            ]
        ),
        execution_id="run-ds-07",
    )

    # An impossible constraint changes nothing in Phase B ...
    assert result.status == "completed"
    # ... but it is never silently ignored.
    assert "constraint:not_enforced:min_rows" in result.deviations


def test_zero_target_dataset_is_orchestration_usable_but_not_readiness(tmp_path):
    """The central Phase B distinction, asserted end to end."""

    manager, settings = _workspace(tmp_path)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(requirements=[{"dataset_id": "ds"}]), execution_id="run-ds-08"
    )

    assert result.status == "completed", "mock orchestration works"
    metadata = result.dataset_metadata[0]
    # features are unresolved, so the projection is empty
    assert metadata.feature_columns == []
    # and nothing claims the dataset is ready for training
    assert result.implementation_details["mock"]["dataset_readiness_assessed"] is False
    assert "roles" in " ".join(result.deviations)


def test_resolved_target_survives_even_when_features_are_unresolved(tmp_path):
    manager, settings = _workspace(tmp_path)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(requirements=[{"dataset_id": "ds"}]), execution_id="run-ds-09"
    )

    metadata = result.dataset_metadata[0]
    assert metadata.target_columns == ["v"]
    assert metadata.feature_columns == []


def test_executor_does_not_write_into_raw_data(tmp_path):
    """The raw tree is byte-identical before and after an execution."""

    manager, settings = _workspace(tmp_path)
    raw_root = settings.raw_root
    before = {
        path.relative_to(raw_root): path.read_bytes()
        for path in raw_root.rglob("*")
        if path.is_file()
    }

    executor = ExperimentExecutor(manager, settings)
    executor.execute(
        _spec(requirements=[{"dataset_id": "ds"}]), execution_id="run-ds-10"
    )

    after = {
        path.relative_to(raw_root): path.read_bytes()
        for path in raw_root.rglob("*")
        if path.is_file()
    }
    assert before == after


def test_sample_count_is_exact_only(tmp_path):
    """Inspection runs in FULL mode, so the count is genuinely exact."""

    manager, settings = _workspace(tmp_path)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(requirements=[{"dataset_id": "ds"}]), execution_id="run-ds-11"
    )

    assert result.dataset_metadata[0].sample_count == 2
