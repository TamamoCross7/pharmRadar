from src.exceptions import NotFoundException
from src.trials.constants import ErrorCode


class TrialNotFoundException(NotFoundException):
    """Raised when a clinical trial record cannot be found."""

    def __init__(self, nct_id: str) -> None:
        super().__init__(
            message=f"Clinical trial {nct_id} not found",
            error_code=ErrorCode.TRIAL_NOT_FOUND,
        )
