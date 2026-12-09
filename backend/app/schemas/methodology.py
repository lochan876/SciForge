
from typing import Any

from pydantic import BaseModel

from backend.app.schemas.common import (
    SourceEvidence,
    UncertaintyInfo,
)


class ExtractedMethodology(BaseModel):
    """Represent methodology extracted from a research paper."""

    methodology_id: str
    paper_id: str
    research_objective: str | None
    problem_type: str | None
    dataset_names: list[str]
    model_architecture: str | None
    preprocessing: dict[str, Any] | None
    training_method: dict[str, Any] | None
    hyperparameters: dict[str, Any]
    evaluation_metrics: list[str]
    evidence: list[SourceEvidence]
    uncertainties: list[UncertaintyInfo]
