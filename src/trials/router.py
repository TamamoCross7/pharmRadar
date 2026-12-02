from typing import Annotated

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select

from src.database import DbDep
from src.exceptions import ErrorResponse
from src.trials import service as trial_service
from src.trials.dependencies import ValidTrialDep
from src.trials.models import ClinicalTrial
from src.trials.schemas import TrialDetail, TrialListResponse, TrialSummary

router = APIRouter(prefix="/api/v1/trials", tags=["trials"])


@router.get(
    "",
    summary="List clinical trials",
    description="List oncology clinical trials stored in the registry database.",
)
async def list_trials_endpoint(
    db: DbDep,
    phase: Annotated[str | None, Query(max_length=64)] = None,
    overall_status: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TrialListResponse:
    stmt = select(ClinicalTrial)
    if phase:
        stmt = stmt.where(ClinicalTrial.phase == phase)
    if overall_status:
        stmt = stmt.where(ClinicalTrial.overall_status == overall_status)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int((await db.execute(count_stmt)).scalar_one())
    items = list(
        (
            await db.execute(stmt.order_by(ClinicalTrial.id.desc()).limit(limit).offset(offset))
        ).scalars()
    )
    return TrialListResponse(
        total=total,
        items=[TrialSummary.model_validate(item) for item in items],
    )


@router.get(
    "/{nct_id}",
    summary="Get clinical trial detail by NCT ID",
    description="Returns trial metadata, linked drugs, field changelogs, and linked literature.",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Trial not found"},
    },
)
async def get_trial_detail_endpoint(trial: ValidTrialDep, db: DbDep) -> TrialDetail:
    return await trial_service.get_trial_detail(db, trial)
