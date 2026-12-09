from pydantic import BaseModel


class DatasetMetadata(BaseModel):
    """Represent metadata about a research dataset."""

    dataset_id: str
    name: str
    source: str | None
    version: str | None
    format: str
    task_type: str | None
    feature_columns: list[str]
    target_columns: list[str]
    sample_count: int | None
    file_location: str | None
    fingerprint: str | None
    preprocessing_status: str