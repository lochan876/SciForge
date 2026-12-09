from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from backend.app.schemas.evaluation import EvaluationResult


class ReproducibilityReport(BaseModel):
    """Represent the reproducibility assessment of a research experiment."""

    report_id: str
    experiment_id: str
    execution_ids: list[str]
    paper_id: str

    methodology_summary: str
    implementation_summary: str

    evaluation_results: list[EvaluationResult]
    discrepancy_analysis: dict[str, Any]

    deviations: list[str]
    limitations: list[str]

    reproduction_assessment: Literal[
    "not_assessed",
    "incomplete",
    "completed_with_deviations",
    "results_consistent",
    "results_inconsistent",
]
    generated_at: datetime
    