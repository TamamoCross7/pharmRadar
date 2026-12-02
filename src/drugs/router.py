from typing import Annotated

from fastapi import APIRouter, Query, status

from src.database import DbDep
from src.drugs import service as drug_service
from src.drugs.dependencies import ValidDrugDep
from src.drugs.schemas import DrugDetail, DrugListResponse, DrugSummary
from src.exceptions import ErrorResponse

router = APIRouter(prefix="/api/v1/drugs", tags=["drugs"])


@router.get(
    "",
    summary="List or search oncology drugs",
    description="Search drug master records using SQLite FTS5 full-text indexing when q is set.",
)
async def list_drugs_endpoint(
    db: DbDep,
    q: Annotated[str | None, Query(max_length=128, description="Full-text search query")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DrugListResponse:
    total, items = await drug_service.list_drugs(db, query=q, limit=limit, offset=offset)
    return DrugListResponse(
        total=total,
        items=[DrugSummary.model_validate(item) for item in items],
    )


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
