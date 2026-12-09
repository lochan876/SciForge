
from typing import Any, Literal

from pydantic import BaseModel


class SourceEvidence(BaseModel):
    """Trace extracted information to its original research paper."""

    evidence_id: str
    paper_id: str
    page_number: int | None
    section: str | None
    quoted_text: str | None
    extracted_value: str
    extraction_method: str


class UncertaintyInfo(BaseModel):
    """Record missing, ambiguous, or inferred information."""

    field_name: str
    status: Literal["known", "missing", "ambiguous", "inferred"]
    explanation: str
    evidence_ids: list[str]


class APIError(BaseModel):
    """Standard API error representation."""

    error_code: str
    message: str
    details: dict[str, Any] | None
    request_id: str | None
