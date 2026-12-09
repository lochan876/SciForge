
from datetime import datetime

from pydantic import BaseModel


class PaperMetadata(BaseModel):
    """Metadata representing an uploaded research paper."""

    paper_id: str
    title: str
    authors: list[str]
    abstract: str | None
    publication_year: int | None
    source_file: str
    file_hash: str
    processing_status: str
    created_at: datetime
