import pytest
from pydantic import ValidationError

from backend.app.schemas import (
    APIError,
    DatasetMetadata,
    EvaluationResult,
    ExecutionResult,
    ExperimentSpec,
    ExtractedMethodology,
    PaperMetadata,
    ReproducibilityReport,
    SourceEvidence,
    UncertaintyInfo,
)


def test_source_evidence_schema():
    evidence = SourceEvidence(
        evidence_id="ev-001",
        paper_id="paper-001",
        page_number=3,
        section="Methodology",
        quoted_text="Example evidence",
        extracted_value="Example value",
        extraction_method="text_extraction",
    )

    assert evidence.paper_id == "paper-001"


def test_uncertainty_schema():
    uncertainty = UncertaintyInfo(
        field_name="learning_rate",
        status="missing",
        explanation="Not specified in the paper",
        evidence_ids=[],
    )

    assert uncertainty.status == "missing"


def test_api_error_schema():
    error = APIError(
        error_code="INVALID_INPUT",
        message="Invalid input",
        details=None,
        request_id=None,
    )

    assert error.error_code == "INVALID_INPUT"


def test_paper_metadata_schema():
    paper = PaperMetadata(
        paper_id="paper-001",
        title="Example Research Paper",
        authors=["Author A"],
        abstract=None,
        publication_year=2025,
        source_file="example.pdf",
        file_hash="abc123",
        processing_status="uploaded",
        created_at="2026-12-09T12:00:00",
    )

    assert paper.paper_id == "paper-001"


def test_methodology_schema():
    methodology = ExtractedMethodology(
        methodology_id="method-001",
        paper_id="paper-001",
        research_objective="Test forecasting accuracy",
        problem_type="regression",
        dataset_names=["Dataset A"],
        model_architecture="LSTM",
        preprocessing=None,
        training_method=None,
        hyperparameters={"epochs": 10},
        evaluation_metrics=["RMSE"],
        evidence=[],
        uncertainties=[],
    )

    assert methodology.model_architecture == "LSTM"


def test_dataset_schema():
    dataset = DatasetMetadata(
        dataset_id="dataset-001",
        name="Dataset A",
        source=None,
        version=None,
        format="CSV",
        task_type="regression",
        feature_columns=["feature_1"],
        target_columns=["target"],
        sample_count=100,
        file_location=None,
        fingerprint=None,
        preprocessing_status="pending",
    )

    assert dataset.sample_count == 100


def test_experiment_schema():
    experiment = ExperimentSpec(
        experiment_id="exp-001",
        schema_version="1.0",
        paper_id="paper-001",
        methodology_id="method-001",
        experiment_name="Example experiment",
        objective="Reproduce forecasting results",
        task_type="regression",
        dataset_requirements=[],
        model_configuration={},
        preprocessing_configuration={},
        training_configuration={},
        evaluation_configuration={},
        random_seed=42,
        resource_constraints=None,
        evidence=[],
        uncertainties=[],
        assumptions=[],
        validation_status="validated",
    )

    assert experiment.validation_status == "validated"


def test_execution_schema():
    execution = ExecutionResult(
        execution_id="run-001",
        experiment_id="exp-001",
        attempt_number=1,
        status="completed",
        started_at=None,
        completed_at=None,
        dataset_metadata=[],
        implementation_details={},
        environment={},
        execution_configuration={},
        metrics={"RMSE": 0.25},
        runtime_seconds=10.5,
        resource_usage=None,
        artifacts=[],
        logs_reference=None,
        deviations=[],
        error=None,
    )

    assert execution.status == "completed"


def test_evaluation_schema():
    evaluation = EvaluationResult(
        evaluation_id="eval-001",
        experiment_id="exp-001",
        execution_id="run-001",
        metric_name="RMSE",
        reproduced_value=0.25,
        published_value=0.20,
        absolute_difference=0.05,
        relative_difference=0.25,
        comparison_status="different",
        evaluation_notes=None,
    )

    assert evaluation.metric_name == "RMSE"


def test_report_schema():
    report = ReproducibilityReport(
        report_id="report-001",
        experiment_id="exp-001",
        execution_ids=["run-001"],
        paper_id="paper-001",
        methodology_summary="Example methodology",
        implementation_summary="Example implementation",
        evaluation_results=[],
        discrepancy_analysis={},
        deviations=[],
        limitations=[],
        reproduction_assessment="results_consistent",
        generated_at="2026-12-09T12:00:00",
    )

    assert report.reproduction_assessment == "results_consistent"


@pytest.mark.parametrize(
    "model,field,invalid_value",
    [
        (ExperimentSpec, "validation_status", "invalid"),
        (ExecutionResult, "status", "unknown"),
        (ReproducibilityReport, "reproduction_assessment", "success"),
    ],
)
def test_invalid_status_values_are_rejected(model, field, invalid_value):
    from pydantic import TypeAdapter

    adapter = TypeAdapter(model.model_fields[field].annotation)

    with pytest.raises(ValidationError):
        adapter.validate_python(invalid_value)
