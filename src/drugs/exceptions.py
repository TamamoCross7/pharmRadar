from src.drugs.constants import ErrorCode
from src.exceptions import NotFoundException


class DrugNotFoundException(NotFoundException):
    """Raised when a drug record cannot be found."""

    def __init__(self, drug_id: int) -> None:
        super().__init__(
            message=f"Drug {drug_id} not found",
            error_code=ErrorCode.DRUG_NOT_FOUND,
        )
