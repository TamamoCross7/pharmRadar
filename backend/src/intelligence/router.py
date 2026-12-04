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
        q=q,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    return RdEventListResponse(
        total=total,
        items=[RdEventSummary.model_validate(item) for item in items],
    )
