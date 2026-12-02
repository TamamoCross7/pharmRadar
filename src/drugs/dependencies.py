from typing import Annotated

from fastapi import Depends

from src.database import DbDep
from src.drugs import service as drug_service
from src.drugs.exceptions import DrugNotFoundException
from src.drugs.models import Drug


async def valid_drug_id(drug_id: int, db: DbDep) -> Drug:
    """Resolve a drug by ID or raise DrugNotFoundException."""
    drug = await drug_service.get_drug_by_id(db, drug_id)
    if drug is None:
        raise DrugNotFoundException(drug_id)
    return drug


ValidDrugDep = Annotated[Drug, Depends(valid_drug_id)]
