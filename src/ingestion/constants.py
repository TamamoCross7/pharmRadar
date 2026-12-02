from enum import StrEnum


class SourceKind(StrEnum):
    """Origin kind for a registered data source."""

    PUBLIC_DB = "PUBLIC_DB"
    WECHAT_MP = "WECHAT_MP"
    REGULATORY = "REGULATORY"
    DISCLOSURE = "DISCLOSURE"
    CONFERENCE = "CONFERENCE"


class CollectionLevel(StrEnum):
    """Technical & compliance ingestion tier (L1-L4)."""

    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    L4 = "L4"


class SourceTier(StrEnum):
    """Priority tier for the oncology MVP."""

    P0 = "P0"
    P1 = "P1"
    T1 = "T1"
    T2 = "T2"


class SyncStatus(StrEnum):
    """Execution status of a data source sync run."""

    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
