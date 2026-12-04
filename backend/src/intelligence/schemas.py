from datetime import date, datetime

from pydantic import Field

from src.models import CustomModel


class RdEventSummary(CustomModel):
    """R&D breakthrough and risk radar event representation."""

    id: int
    event_type: str
    severity: str
    title: str
    zh_title: str | None = None
    zh_summary: str | None = None
    event_date: date | None = None
    drug_id: int | None = None
    clinical_trial_id: int | None = None
    evidence_doc_id: int | None = None
    evidence_tier: str
    source_url: str | None = None
    review_status: str
    is_ai_pharma: bool = False
    ai_tags: list[str] = Field(default_factory=list)
    updated_at: datetime


class RdEventListResponse(CustomModel):
    """Paginated list response for R&D radar events."""

    total: int
    items: list[RdEventSummary]
