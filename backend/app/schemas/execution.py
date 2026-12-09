from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from backend.app.schemas.common import APIError
from backend.app.schemas.dataset import DatasetMetadata


class ExecutionResult(BaseModel):
    """Represent the result and execution details of an experiment run."""

    execution_id: str
    experiment_id: str
    attempt_number: int
    status: Literal[
    "queued",
    "preparing",
    "running",
    "completed",
    "failed",
    "cancelled",
]

    started_at: datetime | None
    completed_at: datetime | None

    dataset_metadata: list[DatasetMetadata]
    implementation_details: dict[str, Any]
    environment: dict[str, Any]
    execution_configuration: dict[str, Any]

    metrics: dict[str, Any] | None
    runtime_seconds: float | None
    resource_usage: dict[str, Any] | None

    artifacts: list[dict[str, Any]]
    logs_reference: str | None
    deviations: list[str]

    error: APIError | None