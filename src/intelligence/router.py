from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import desc, func, select

from src.database import DbDep
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.models import RdEvent
from src.intelligence.schemas import RdEventListResponse, RdEventSummary

router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])


@router.get(
    "/events",
    summary="List R&D radar events",
    description="Filter breakthrough and risk events by event_type, severity, or evidence_tier.",
)
async def list_events_endpoint(
    db: DbDep,
    event_type: Annotated[EventType | None, Query()] = None,
    severity: Annotated[EventSeverity | None, Query()] = None,
    evidence_tier: Annotated[EvidenceTier | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RdEventListResponse:
    stmt = select(RdEvent)
    if event_type is not None:
        stmt = stmt.where(RdEvent.event_type == event_type.value)
    if severity is not None:
        stmt = stmt.where(RdEvent.severity == severity.value)
    if evidence_tier is not None:
        stmt = stmt.where(RdEvent.evidence_tier == evidence_tier.value)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int((await db.execute(count_stmt)).scalar_one())
    items = list(
        (
            await db.execute(
                stmt.order_by(desc(RdEvent.event_date), desc(RdEvent.id))
                .limit(limit)
                .offset(offset)
            )
        ).scalars()
    )
    return RdEventListResponse(
        total=total,
        items=[RdEventSummary.model_validate(item) for item in items],
    )
