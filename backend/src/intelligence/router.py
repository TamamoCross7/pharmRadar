from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from src.database import DbDep
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.schemas import RdEventListResponse, RdEventSummary
from src.portal import service as portal_service

router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])


@router.get(
    "/events",
    summary="List R&D radar events",
    description=(
        "Filter breakthrough and risk events by type, severity, tier, keyword, or date range."
    ),
)
async def list_events_endpoint(
    db: DbDep,
    event_type: Annotated[EventType | None, Query()] = None,
    severity: Annotated[EventSeverity | None, Query()] = None,
    evidence_tier: Annotated[EvidenceTier | None, Query()] = None,
    risk_only: Annotated[bool, Query()] = False,
    ai_pharma_only: Annotated[bool, Query()] = False,
    q: Annotated[str | None, Query(max_length=128)] = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RdEventListResponse:
    total, items = await portal_service.list_radar_events_portal(
        db,
        event_type=event_type.value if event_type else None,
        severity=severity.value if severity else None,
        evidence_tier=evidence_tier.value if evidence_tier else None,
        risk_only=risk_only,
        ai_pharma_only=ai_pharma_only,
        q=q,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    ai_event_ids = await portal_service.get_ai_pharma_event_ids(db, items)
    summaries: list[RdEventSummary] = []
    for item in items:
        summary = RdEventSummary.model_validate(item)
        if item.id in ai_event_ids and not summary.is_ai_pharma:
            tags = list(summary.ai_tags)
            if "ai_pharma" not in tags:
                tags.insert(0, "ai_pharma")
            summary = summary.model_copy(update={"is_ai_pharma": True, "ai_tags": tags})
        summaries.append(summary)
    return RdEventListResponse(total=total, items=summaries)
