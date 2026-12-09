from pydantic import BaseModel


class EvaluationResult(BaseModel):
    """Represent the comparison between published and reproduced results."""

    evaluation_id: str
    experiment_id: str
    execution_id: str

    metric_name: str

    reproduced_value: float | None
    published_value: float | None

    absolute_difference: float | None
    relative_difference: float | None

    comparison_status: str
    evaluation_notes: str | None