from typing import Any, Literal

from pydantic import BaseModel

from backend.app.schemas.common import (
    SourceEvidence,
    UncertaintyInfo,
)


class ExperimentSpec(BaseModel):
    """Define a structured, reproducible research experiment."""

    experiment_id: str
    schema_version: str
    paper_id: str
    methodology_id: str
    experiment_name: str
    objective: str
    task_type: str

    dataset_requirements: list[dict[str, Any]]
    model_configuration: dict[str, Any]
    preprocessing_configuration: dict[str, Any]
    training_configuration: dict[str, Any]
    evaluation_configuration: dict[str, Any]

    random_seed: int | None
    resource_constraints: dict[str, Any] | None

    evidence: list[SourceEvidence]
    uncertainties: list[UncertaintyInfo]
    assumptions: list[str]

    validation_status: Literal[
    "draft",
    "needs_review",
    "validated",
    "rejected",
]