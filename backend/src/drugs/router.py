from typing import Annotated

from fastapi import APIRouter, Query, status

from src.database import DbDep
from src.drugs import service as drug_service
from src.drugs.constants import ReviewStatus
from src.drugs.dependencies import ValidDrugDep
from src.drugs.schemas import DrugDetail, DrugListResponse, DrugSummary
from src.exceptions import ErrorResponse
from src.portal import service as portal_service

router = APIRouter(prefix="/api/v1/drugs", tags=["drugs"])


@router.get(
    "",
    summary="List or search oncology drugs",
    description="Search drug master records with FTS5, alias resolution, and faceted filters.",
)
async def list_drugs_endpoint(
    db: DbDep,
    q: Annotated[str | None, Query(max_length=128, description="Full-text search query")] = None,
    modality: Annotated[str | None, Query(max_length=64)] = None,
    phase: Annotated[str | None, Query(max_length=64)] = None,
    target: Annotated[str | None, Query(max_length=64)] = None,
    review_status: Annotated[ReviewStatus | None, Query()] = None,
    ai_pharma_only: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DrugListResponse:
    total, rows = await portal_service.search_drugs_portal(
        db,
        q=q,
        modality=modality,
        phase=phase,
        target_symbol=target,
        review_status=review_status.value if review_status else None,
        ai_pharma_only=ai_pharma_only,
        limit=limit,
        offset=offset,
    )
    items = [
        DrugSummary.model_validate(row["drug"]).model_copy(
            update={
                "trial_count": row["trial_count"],
                "targets": row["targets"],
                "is_ai_pharma": row["is_ai_pharma"],
                "ai_tags": row["ai_tags"],
            }
        )
        for row in rows
    ]
    return DrugListResponse(total=total, items=items)


@router.get(
    "/{drug_id}",
    summary="Get full cross-entity drug profile",
    description="Returns drug metadata, targets, aliases, FDA approvals, trials, and literature.",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Drug not found"},
    },
)
async def get_drug_detail_endpoint(drug: ValidDrugDep, db: DbDep) -> DrugDetail:
    return await drug_service.get_drug_profile(db, drug)
