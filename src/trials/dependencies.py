from typing import Annotated

from fastapi import Depends

from src.database import DbDep
from src.trials import service as trial_service
from src.trials.exceptions import TrialNotFoundException
from src.trials.models import ClinicalTrial


async def valid_nct_id(nct_id: str, db: DbDep) -> ClinicalTrial:
    """Resolve a clinical trial by NCT ID or raise TrialNotFoundException."""
    trial = await trial_service.get_trial_by_nct_id(db, nct_id.strip().upper())
    if trial is None:
        raise TrialNotFoundException(nct_id)
    return trial


ValidTrialDep = Annotated[ClinicalTrial, Depends(valid_nct_id)]
