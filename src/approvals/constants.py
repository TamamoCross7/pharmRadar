from enum import StrEnum


class RegulatoryAgency(StrEnum):
    """Supported drug regulatory agencies."""

    FDA = "FDA"
    EMA = "EMA"
    NMPA = "NMPA"
    PMDA = "PMDA"
