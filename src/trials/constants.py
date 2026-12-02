from enum import StrEnum


class EndpointType(StrEnum):
    """Structured clinical trial endpoint classification."""

    OS = "OS"
    PFS = "PFS"
    ORR = "ORR"
    DOR = "DOR"
    CR = "CR"
    TRAE = "TRAE"
    OTHER = "OTHER"


class ErrorCode(StrEnum):
    """Domain error codes for clinical trials."""

    TRIAL_NOT_FOUND = "TRIAL_NOT_FOUND"
