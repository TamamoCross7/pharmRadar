from datetime import date, datetime
from typing import Any

from pydantic import Field

from src.models import CustomModel


class TargetLinkOut(CustomModel):
    """Linked molecular target and mechanism of action."""

    id: int
    hgnc_symbol: str
    name: str | None = None
    uniprot_accession: str | None = None
    action_type: str | None = None
    mechanism_of_action: str | None = None
    is_primary: bool


class DrugAliasOut(CustomModel):
    """Registered alias / code name for a drug."""

    alias: str
    alias_type: str
    source_name: str | None = None


class DrugTrialLinkOut(CustomModel):
    """Concise clinical trial linked to a drug."""

    nct_id: str
    brief_title: str
    phase: str | None = None
    overall_status: str | None = None
    has_results: bool
    last_update_posted_date: date | None = None


class DrugApprovalOut(CustomModel):
    """Regulatory approval linked to a drug."""

    agency: str
    application_number: str
    submission_number: str | None = None
    brand_name: str | None = None
    approval_type: str | None = None
    approval_date: date | None = None
    source_url: str | None = None


class LinkedEvidenceOut(CustomModel):
    """Linked literature / disclosure evidence document."""

    id: int
    doc_type: str
    source_name: str
    external_id: str
    title: str
    published_at: datetime | None = None
    url: str | None = None
    evidence_tier: str
    is_preprint: bool


class DrugSummary(CustomModel):
    """Concise drug representation for list & search endpoints."""

    id: int
    canonical_name: str
    inn_name: str | None = None
    modality: str
    highest_phase: str | None = None
    chembl_id: str | None = None
    fda_unii: str | None = None
    pubchem_cid: str | None = None
    review_status: str
    is_ai_pharma: bool = False
    ai_tags: list[str] = Field(default_factory=list)
    updated_at: datetime
    trial_count: int = 0
    targets: list[str] = Field(default_factory=list)


class DrugDetail(DrugSummary):
    """Full cross-entity drug profile."""

    description: str | None = None
    extra_meta: dict[str, Any] | None = None
    created_at: datetime
    targets: list[TargetLinkOut] = []
    aliases: list[DrugAliasOut] = []
    approvals: list[DrugApprovalOut] = []
    trials: list[DrugTrialLinkOut] = []
    evidence_docs: list[LinkedEvidenceOut] = []


class DrugListResponse(CustomModel):
    """Paginated list response for drugs."""

    total: int
    items: list[DrugSummary]
