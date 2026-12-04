import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs import service as drug_service
from src.drugs.constants import EntityType, ReviewStatus
from src.drugs.models import Drug, EntityAlias, Organization
from src.ingestion.pharma_watchlist import (
    DEFAULT_WATCHLIST_PATH,
    load_pharma_watchlist,
    upsert_watchlist_organizations,
)
from src.intelligence.constants import DocType, EventSeverity, EventType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent
from src.trials.models import ClinicalTrial, TrialDrug

ACTIVE_TRIAL_STATUSES: frozenset[str] = frozenset(
    {
        "RECRUITING",
        "ACTIVE_NOT_RECRUITING",
        "NOT_YET_RECRUITING",
        "ENROLLING_BY_INVITATION",
    }
)

_PHASE_TABLE: dict[str, tuple[str, int]] = {
    "preclinical": ("PRECLINICAL", 0),
    "discovery": ("PRECLINICAL", 0),
    "临床前": ("PRECLINICAL", 0),
    "earlyphase1": ("EARLY_PHASE1", 1),
    "early_phase1": ("EARLY_PHASE1", 1),
    "phase0": ("EARLY_PHASE1", 1),
    "phase1": ("PHASE1", 2),
    "phasei": ("PHASE1", 2),
    "i期": ("PHASE1", 2),
    "1期": ("PHASE1", 2),
    "phase1/phase2": ("PHASE1/PHASE2", 3),
    "phase1/2": ("PHASE1/PHASE2", 3),
    "phase1_2": ("PHASE1/PHASE2", 3),
    "phase12": ("PHASE1/PHASE2", 3),
    "i/ii期": ("PHASE1/PHASE2", 3),
    "phase2": ("PHASE2", 4),
    "phaseii": ("PHASE2", 4),
    "ii期": ("PHASE2", 4),
    "2期": ("PHASE2", 4),
    "phase2/phase3": ("PHASE2/PHASE3", 5),
    "phase2/3": ("PHASE2/PHASE3", 5),
    "phase2_3": ("PHASE2/PHASE3", 5),
    "phase23": ("PHASE2/PHASE3", 5),
    "ii/iii期": ("PHASE2/PHASE3", 5),
    "phase3": ("PHASE3", 6),
    "phaseiii": ("PHASE3", 6),
    "iii期": ("PHASE3", 6),
    "3期": ("PHASE3", 6),
    "nda": ("NDA_BLA", 7),
    "bla": ("NDA_BLA", 7),
    "nda/bla": ("NDA_BLA", 7),
    "nda_bla": ("NDA_BLA", 7),
    "filed": ("NDA_BLA", 7),
    "submitted": ("NDA_BLA", 7),
    "上市申请": ("NDA_BLA", 7),
    "phase4": ("PHASE4", 7),
    "phaseiv": ("PHASE4", 7),
    "iv期": ("PHASE4", 7),
    "approved": ("APPROVED", 8),
    "marketed": ("APPROVED", 8),
    "已上市": ("APPROVED", 8),
    "获批": ("APPROVED", 8),
}


class PipelineAssetEntry(BaseModel):
    """Single asset row extracted from a company's quarterly/annual R&D pipeline table."""

    model_config = ConfigDict(extra="ignore")

    drug_name: str
    aliases: list[str] = Field(default_factory=list)
    target: str | None = None
    indication: str | None = None
    phase: str
    status: str = "ACTIVE"
    nct_ids: list[str] = Field(default_factory=list)
    notes: str | None = None


class PipelineSnapshotFile(BaseModel):
    """Structured quarterly/annual pipeline snapshot for reconciliation."""

    model_config = ConfigDict(extra="ignore")

    company_code: str
    company_name: str | None = None
    period: str
    as_of_date: date
    source_url: str | None = None
    source_title: str | None = None
    assets: list[PipelineAssetEntry]


@dataclass(slots=True)
class ReconciliationFinding:
    """Single discrepancy or milestone detected during pipeline reconciliation."""

    finding_type: str
    severity: EventSeverity
    asset_name: str
    detail: str
    drug_id: int | None = None
    clinical_trial_id: int | None = None
    stale_nct_ids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PipelineReconcileSummary:
    """Outcome summary for a quarterly pipeline snapshot reconciliation."""

    company_code: str
    company_name: str
    period: str
    previous_period: str | None
    as_of_date: date
    assets_checked: int
    matched_drugs: int
    findings: list[ReconciliationFinding]
    events_generated: int
    evidence_doc_id: int


def load_pipeline_snapshot(path: Path) -> PipelineSnapshotFile:
    """Load and validate a pipeline snapshot JSON file."""
    if not path.exists():
        raise FileNotFoundError(f"Pipeline snapshot file not found: {path}")
    raw_data = json.loads(path.read_text(encoding="utf-8"))
    return PipelineSnapshotFile.model_validate(raw_data)


def normalize_pipeline_phase(raw_phase: str | None) -> tuple[str, int | None]:
    """Normalize arbitrary pipeline phase strings into (canonical_phase, rank)."""
    if not raw_phase:
        return "UNKNOWN", None
    compact = "".join(raw_phase.strip().lower().split())
    if compact in _PHASE_TABLE:
        return _PHASE_TABLE[compact]
    # Also try replacing hyphens or spaces around slashes
    collapsed = compact.replace("-", "_")
    if collapsed in _PHASE_TABLE:
        return _PHASE_TABLE[collapsed]
    return raw_phase.strip().upper(), None


def _reconcile_fingerprint(
    company_code: str,
    period: str,
    finding_type: str,
    norm_asset_key: str,
) -> str:
    raw = f"PIPELINE_RECONCILE|{company_code}|{period}|{finding_type}|{norm_asset_key}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _asset_keys(asset: PipelineAssetEntry) -> list[str]:
    keys: list[str] = []
    for candidate in [asset.drug_name, *asset.aliases]:
        norm = drug_service.normalize_alias_key(candidate)
        if norm and norm not in keys:
            keys.append(norm)
    return keys


async def _resolve_organization(
    session: AsyncSession,
    snapshot: PipelineSnapshotFile,
    watchlist_path: Path | None,
) -> tuple[int, str]:
    target_path = watchlist_path or DEFAULT_WATCHLIST_PATH
    if target_path.exists():
        entries = load_pharma_watchlist(target_path, enabled_only=False)
        matching = [e for e in entries if e.code.lower() == snapshot.company_code.strip().lower()]
        if matching:
            code_to_id = await upsert_watchlist_organizations(session, matching)
            entry = matching[0]
            return code_to_id[entry.code], snapshot.company_name or entry.zh_name or entry.name

    fallback_name = (snapshot.company_name or snapshot.company_code).strip()
    norm_target = drug_service.normalize_alias_key(fallback_name)
    for org in (await session.execute(select(Organization))).scalars():
        if drug_service.normalize_alias_key(org.name) == norm_target:
            return org.id, fallback_name

    org = Organization(name=fallback_name, org_type="PHARMA")
    session.add(org)
    await session.flush()
    return org.id, fallback_name


async def _find_previous_snapshot(
    session: AsyncSession,
    company_code: str,
    current_period: str,
) -> PipelineSnapshotFile | None:
    prefix = f"PIPELINE:{company_code}:"
    current_ext = f"PIPELINE:{company_code}:{current_period}"
    stmt = (
        select(EvidenceDoc)
        .where(
            EvidenceDoc.doc_type == DocType.PIPELINE_SNAPSHOT,
            EvidenceDoc.external_id.like(f"{prefix}%"),
            EvidenceDoc.external_id != current_ext,
        )
        .order_by(EvidenceDoc.published_at.desc(), EvidenceDoc.id.desc())
    )
    prev_doc = (await session.execute(stmt)).scalars().first()
    if prev_doc is None or not prev_doc.extra_meta:
        return None
    raw_snapshot = prev_doc.extra_meta.get("snapshot")
    if not isinstance(raw_snapshot, dict):
        return None
    return PipelineSnapshotFile.model_validate(raw_snapshot)


async def _upsert_snapshot_doc(
    session: AsyncSession,
    snapshot: PipelineSnapshotFile,
    *,
    company_name: str,
    org_id: int,
) -> EvidenceDoc:
    ext_id = f"PIPELINE:{snapshot.company_code}:{snapshot.period}"
    title = snapshot.source_title or f"{company_name} Pipeline Snapshot ({snapshot.period})"
    pub_dt = datetime(
        snapshot.as_of_date.year,
        snapshot.as_of_date.month,
        snapshot.as_of_date.day,
        tzinfo=UTC,
    )
    meta = {
        "company_code": snapshot.company_code,
        "period": snapshot.period,
        "as_of_date": snapshot.as_of_date.isoformat(),
        "snapshot": snapshot.model_dump(mode="json"),
    }

    doc = (
        await session.execute(
            select(EvidenceDoc).where(
                EvidenceDoc.doc_type == DocType.PIPELINE_SNAPSHOT,
                EvidenceDoc.external_id == ext_id,
            )
        )
    ).scalar_one_or_none()

    if doc is None:
        doc = EvidenceDoc(
            doc_type=DocType.PIPELINE_SNAPSHOT,
            source_name=f"{company_name} Pipeline ({snapshot.period})",
            external_id=ext_id,
            title=title,
            published_at=pub_dt,
            url=snapshot.source_url[:512] if snapshot.source_url else None,
            evidence_tier=EvidenceTier.L3,
            is_preprint=False,
            extra_meta=meta,
        )
        session.add(doc)
        await session.flush()
    else:
        doc.title = title
        doc.published_at = pub_dt
        doc.url = snapshot.source_url[:512] if snapshot.source_url else None
        doc.extra_meta = meta
        await session.flush()

    existing_link = (
        await session.execute(
            select(DocEntityLink).where(
                DocEntityLink.doc_type == DocType.PIPELINE_SNAPSHOT,
                DocEntityLink.doc_id == doc.id,
                DocEntityLink.entity_type == EntityType.ORGANIZATION,
                DocEntityLink.entity_id == org_id,
            )
        )
    ).scalar_one_or_none()
    if existing_link is None:
        session.add(
            DocEntityLink(
                doc_type=DocType.PIPELINE_SNAPSHOT,
                doc_id=doc.id,
                entity_type=EntityType.ORGANIZATION,
                entity_id=org_id,
                relation_role="PUBLISHER",
                extracted_by="PIPELINE_SNAPSHOT",
            )
        )
    return doc


async def reconcile_pipeline_snapshot(
    session: AsyncSession,
    snapshot: PipelineSnapshotFile,
    *,
    previous_snapshot: PipelineSnapshotFile | None = None,
    watchlist_path: Path | None = None,
) -> PipelineReconcileSummary:
    """Reconcile a pharma pipeline snapshot against prior period and ClinicalTrials DB state."""
    org_id, company_name = await _resolve_organization(session, snapshot, watchlist_path)

    prev = previous_snapshot
    if prev is None:
        prev = await _find_previous_snapshot(session, snapshot.company_code, snapshot.period)

    doc = await _upsert_snapshot_doc(session, snapshot, company_name=company_name, org_id=org_id)

    # Load canonical drugs, drug aliases, and clinical trial mappings once.
    drugs = list((await session.execute(select(Drug))).scalars())
    drug_by_id: dict[int, Drug] = {d.id: d for d in drugs}
    drug_by_norm: dict[str, int] = {}
    for d in drugs:
        for raw_name in (d.canonical_name, d.inn_name):
            if raw_name:
                key = drug_service.normalize_alias_key(raw_name)
                if key:
                    drug_by_norm[key] = d.id

    alias_rows = (
        await session.execute(
            select(EntityAlias.normalized_key, EntityAlias.entity_id).where(
                EntityAlias.entity_type == EntityType.DRUG
            )
        )
    ).all()
    for norm_key, entity_id in alias_rows:
        if norm_key and entity_id in drug_by_id and norm_key not in drug_by_norm:
            drug_by_norm[norm_key] = entity_id

    trials = list((await session.execute(select(ClinicalTrial))).scalars())
    trial_by_id: dict[int, ClinicalTrial] = {t.id: t for t in trials}
    trial_by_nct: dict[str, ClinicalTrial] = {t.nct_id.upper(): t for t in trials}

    trials_by_drug_id: dict[int, list[ClinicalTrial]] = {}
    for link in (await session.execute(select(TrialDrug))).scalars():
        trial = trial_by_id.get(link.clinical_trial_id)
        if trial is not None:
            trials_by_drug_id.setdefault(link.drug_id, []).append(trial)

    known_fps: set[str] = set((await session.execute(select(RdEvent.fingerprint))).scalars())

    def resolve_asset_drug_and_trials(
        asset: PipelineAssetEntry,
    ) -> tuple[Drug | None, list[ClinicalTrial]]:
        matched_drug: Drug | None = None
        for key in _asset_keys(asset):
            did = drug_by_norm.get(key)
            if did is not None and did in drug_by_id:
                matched_drug = drug_by_id[did]
                break

        collected_trials: dict[int, ClinicalTrial] = {}
        if matched_drug is not None:
            for t in trials_by_drug_id.get(matched_drug.id, []):
                collected_trials[t.id] = t
        for nct in asset.nct_ids:
            t = trial_by_nct.get(nct.strip().upper())
            if t is not None:
                collected_trials[t.id] = t
        return matched_drug, list(collected_trials.values())

    prev_by_key: dict[str, PipelineAssetEntry] = {}
    if prev is not None:
        for prev_asset in prev.assets:
            for key in _asset_keys(prev_asset):
                prev_by_key[key] = prev_asset

    findings: list[ReconciliationFinding] = []
    matched_drug_ids: set[int] = set()
    events_generated = 0
    current_all_keys: set[str] = set()

    def maybe_add_event(
        *,
        finding_type: str,
        norm_key: str,
        event_type: EventType,
        severity: EventSeverity,
        review_status: ReviewStatus,
        title: str,
        zh_title: str,
        zh_summary: str,
        drug_id: int | None,
        clinical_trial_id: int | None,
    ) -> None:
        nonlocal events_generated
        fp = _reconcile_fingerprint(snapshot.company_code, snapshot.period, finding_type, norm_key)
        if fp in known_fps:
            return
        session.add(
            RdEvent(
                event_type=event_type,
                severity=severity,
                title=title,
                zh_title=zh_title,
                zh_summary=zh_summary,
                event_date=snapshot.as_of_date,
                drug_id=drug_id,
                clinical_trial_id=clinical_trial_id,
                evidence_doc_id=doc.id,
                evidence_tier=EvidenceTier.L3,
                source_url=snapshot.source_url[:512] if snapshot.source_url else None,
                fingerprint=fp,
                review_status=review_status,
            )
        )
        known_fps.add(fp)
        events_generated += 1

    # 1. Reconcile current snapshot assets against previous snapshot & DB
    for asset in snapshot.assets:
        keys = _asset_keys(asset)
        current_all_keys.update(keys)
        norm_primary = keys[0] if keys else asset.drug_name.strip().lower()
        status_upper = (asset.status or "ACTIVE").strip().upper()
        curr_canon, curr_rank = normalize_pipeline_phase(asset.phase)

        drug, linked_trials = resolve_asset_drug_and_trials(asset)
        drug_id = drug.id if drug is not None else None
        if drug_id is not None:
            matched_drug_ids.add(drug_id)

        prev_asset: PipelineAssetEntry | None = None
        for key in keys:
            if key in prev_by_key:
                prev_asset = prev_by_key[key]
                break

        if status_upper in {"DISCONTINUED", "ON_HOLD"}:
            active_trials = [
                t
                for t in linked_trials
                if (t.overall_status or "").upper() in ACTIVE_TRIAL_STATUSES
            ]
            ev_type = (
                EventType.TRIAL_TERMINATED
                if status_upper == "DISCONTINUED"
                else EventType.SAFETY_HOLD
            )
            if active_trials:
                stale_ncts = [t.nct_id for t in active_trials]
                detail = (
                    f"{company_name} 管线快照 ({snapshot.period}) 将 {asset.drug_name} 标为 "
                    f"{status_upper}，但临床库仍有活跃试验：{', '.join(stale_ncts)}"
                )
                findings.append(
                    ReconciliationFinding(
                        finding_type="STALE_ACTIVE_TRIAL",
                        severity=EventSeverity.P1,
                        asset_name=asset.drug_name,
                        detail=detail,
                        drug_id=drug_id,
                        clinical_trial_id=active_trials[0].id,
                        stale_nct_ids=stale_ncts,
                    )
                )
                maybe_add_event(
                    finding_type="STALE_ACTIVE_TRIAL",
                    norm_key=norm_primary,
                    event_type=ev_type,
                    severity=EventSeverity.P1,
                    review_status=ReviewStatus.PENDING,
                    title=(
                        f"[Pipeline Reconcile] {asset.drug_name} {status_upper} "
                        f"with active trial(s) {', '.join(stale_ncts)}"
                    ),
                    zh_title=f"管线对账预警：{asset.drug_name} 已{status_upper}但临床库仍显示活跃",
                    zh_summary=detail,
                    drug_id=drug_id,
                    clinical_trial_id=active_trials[0].id,
                )
            else:
                prev_status = (prev_asset.status if prev_asset else "ACTIVE").strip().upper()
                if prev_status != status_upper:
                    ftype = (
                        "STATUS_DISCONTINUED"
                        if status_upper == "DISCONTINUED"
                        else "STATUS_ON_HOLD"
                    )
                    detail = (
                        f"{company_name} 管线快照 ({snapshot.period}) 显示 {asset.drug_name} "
                        f"状态变为 {status_upper}（{asset.indication or '未注明适应症'}）。"
                    )
                    findings.append(
                        ReconciliationFinding(
                            finding_type=ftype,
                            severity=EventSeverity.P1,
                            asset_name=asset.drug_name,
                            detail=detail,
                            drug_id=drug_id,
                        )
                    )
                    maybe_add_event(
                        finding_type=ftype,
                        norm_key=norm_primary,
                        event_type=ev_type,
                        severity=EventSeverity.P1,
                        review_status=ReviewStatus.PENDING,
                        title=f"[Pipeline Reconcile] {asset.drug_name} marked {status_upper}",
                        zh_title=f"管线状态变更：{asset.drug_name} 标为 {status_upper}",
                        zh_summary=detail,
                        drug_id=drug_id,
                        clinical_trial_id=None,
                    )
            continue

        # Active / Approved / Out-licensed asset: check phase downgrade / upgrade
        prev_rank: int | None = None
        prev_canon: str | None = None
        if prev_asset is not None:
            prev_canon, prev_rank = normalize_pipeline_phase(prev_asset.phase)

        db_canon: str | None = None
        db_rank: int | None = None
        if drug is not None and drug.highest_phase:
            db_canon, db_rank = normalize_pipeline_phase(drug.highest_phase)

        is_downgrade = curr_rank is not None and (
            (prev_rank is not None and curr_rank < prev_rank)
            or (db_rank is not None and curr_rank < db_rank)
        )
        is_upgrade = (
            not is_downgrade
            and curr_rank is not None
            and (
                (prev_rank is not None and curr_rank > prev_rank)
                or (db_rank is not None and db_rank > 0 and curr_rank > db_rank)
            )
        )

        if is_downgrade:
            baseline = (
                f"上期 {prev_canon}"
                if prev_rank is not None and curr_rank < prev_rank
                else f"在库最高分期 {db_canon}"
            )
            detail = (
                f"{company_name} 管线快照 ({snapshot.period}) 显示 {asset.drug_name} "
                f"分期为 {curr_canon}，低于 {baseline}，需核查是否降期或重启动。"
            )
            findings.append(
                ReconciliationFinding(
                    finding_type="PHASE_DOWNGRADE",
                    severity=EventSeverity.P1,
                    asset_name=asset.drug_name,
                    detail=detail,
                    drug_id=drug_id,
                )
            )
            maybe_add_event(
                finding_type="PHASE_DOWNGRADE",
                norm_key=norm_primary,
                event_type=EventType.DISCOVERY,
                severity=EventSeverity.P1,
                review_status=ReviewStatus.PENDING,
                title=f"[Pipeline Reconcile] {asset.drug_name} phase downgraded to {curr_canon}",
                zh_title=f"管线降期预警：{asset.drug_name} 回退至 {curr_canon}",
                zh_summary=detail,
                drug_id=drug_id,
                clinical_trial_id=None,
            )
        elif is_upgrade:
            baseline = (
                f"上期 {prev_canon}"
                if prev_rank is not None and curr_rank > prev_rank
                else f"在库分期 {db_canon}"
            )
            detail = (
                f"{company_name} 管线快照 ({snapshot.period}) 显示 {asset.drug_name} "
                f"推进至 {curr_canon}（较 {baseline} 提升）。"
            )
            findings.append(
                ReconciliationFinding(
                    finding_type="PHASE_UPGRADE",
                    severity=EventSeverity.P1,
                    asset_name=asset.drug_name,
                    detail=detail,
                    drug_id=drug_id,
                )
            )
            maybe_add_event(
                finding_type="PHASE_UPGRADE",
                norm_key=norm_primary,
                event_type=EventType.PHASE_ADVANCE,
                severity=EventSeverity.P1,
                review_status=ReviewStatus.AUTO,
                title=f"[Pipeline Reconcile] {asset.drug_name} advanced to {curr_canon}",
                zh_title=f"管线推进：{asset.drug_name} 升至 {curr_canon}",
                zh_summary=detail,
                drug_id=drug_id,
                clinical_trial_id=None,
            )

        if drug is None:
            findings.append(
                ReconciliationFinding(
                    finding_type="UNTRACKED_ASSET",
                    severity=EventSeverity.P2,
                    asset_name=asset.drug_name,
                    detail=(
                        f"{asset.drug_name}（{curr_canon} / {asset.target or '未知靶点'}）"
                        "尚未匹配到在库药物主档。"
                    ),
                )
            )

    # 2. Detect previously ACTIVE assets removed from current snapshot
    if prev is not None:
        for prev_asset in prev.assets:
            prev_status = (prev_asset.status or "ACTIVE").strip().upper()
            if prev_status != "ACTIVE":
                continue
            prev_keys = _asset_keys(prev_asset)
            if any(k in current_all_keys for k in prev_keys):
                continue

            norm_primary = prev_keys[0] if prev_keys else prev_asset.drug_name.strip().lower()
            drug, linked_trials = resolve_asset_drug_and_trials(prev_asset)
            drug_id = drug.id if drug is not None else None
            active_trials = [
                t
                for t in linked_trials
                if (t.overall_status or "").upper() in ACTIVE_TRIAL_STATUSES
            ]
            stale_ncts = [t.nct_id for t in active_trials]

            drop_detail = (
                f"{prev_asset.drug_name} 曾出现在 {prev.period} 活跃管线中，"
                f"但在 {snapshot.period} 管线快照中已移除（疑似静默终止/让渡）。"
            )
            findings.append(
                ReconciliationFinding(
                    finding_type="DROPPED_FROM_PIPELINE",
                    severity=EventSeverity.P1,
                    asset_name=prev_asset.drug_name,
                    detail=drop_detail,
                    drug_id=drug_id,
                    stale_nct_ids=stale_ncts,
                )
            )

            if active_trials:
                stale_detail = (
                    f"{prev_asset.drug_name} 已从 {snapshot.period} 管线快照移除，"
                    f"但临床库仍有活跃试验：{', '.join(stale_ncts)}"
                )
                findings.append(
                    ReconciliationFinding(
                        finding_type="STALE_ACTIVE_TRIAL",
                        severity=EventSeverity.P1,
                        asset_name=prev_asset.drug_name,
                        detail=stale_detail,
                        drug_id=drug_id,
                        clinical_trial_id=active_trials[0].id,
                        stale_nct_ids=stale_ncts,
                    )
                )
                maybe_add_event(
                    finding_type="STALE_ACTIVE_TRIAL",
                    norm_key=norm_primary,
                    event_type=EventType.TRIAL_TERMINATED,
                    severity=EventSeverity.P1,
                    review_status=ReviewStatus.PENDING,
                    title=(
                        f"[Pipeline Reconcile] {prev_asset.drug_name} dropped from pipeline "
                        f"with active trial(s) {', '.join(stale_ncts)}"
                    ),
                    zh_title=f"静默移出管线预警：{prev_asset.drug_name} 已移出但临床试验仍活跃",
                    zh_summary=stale_detail,
                    drug_id=drug_id,
                    clinical_trial_id=active_trials[0].id,
                )
            else:
                maybe_add_event(
                    finding_type="DROPPED_FROM_PIPELINE",
                    norm_key=norm_primary,
                    event_type=EventType.TRIAL_TERMINATED,
                    severity=EventSeverity.P1,
                    review_status=ReviewStatus.PENDING,
                    title=(
                        f"[Pipeline Reconcile] {prev_asset.drug_name} dropped from "
                        f"{snapshot.period} pipeline"
                    ),
                    zh_title=f"管线移除：{prev_asset.drug_name} 未出现在 {snapshot.period} 管线中",
                    zh_summary=drop_detail,
                    drug_id=drug_id,
                    clinical_trial_id=None,
                )

    return PipelineReconcileSummary(
        company_code=snapshot.company_code,
        company_name=company_name,
        period=snapshot.period,
        previous_period=prev.period if prev is not None else None,
        as_of_date=snapshot.as_of_date,
        assets_checked=len(snapshot.assets),
        matched_drugs=len(matched_drug_ids),
        findings=findings,
        events_generated=events_generated,
        evidence_doc_id=doc.id,
    )


def render_pipeline_reconcile_markdown(summary: PipelineReconcileSummary) -> str:
    """Render a Chinese Markdown audit report for pipeline snapshot reconciliation."""
    lines = [
        f"# 药企研发管线季度对账报告：{summary.company_name}（{summary.period}）",
        "",
        f"- **公司代码**: `{summary.company_code}`",
        f"- **对账基准期**: `{summary.period}`（快照日期：{summary.as_of_date.isoformat()}）",
        f"- **对照前期**: `{summary.previous_period or '无（仅与在库临床试验对照）'}`",
        f"- **核对资产数**: {summary.assets_checked}（匹配在库药物：{summary.matched_drugs}）",
        (
            f"- **发现异动/差异**: {len(summary.findings)} 条"
            f"（新生成雷达事件：{summary.events_generated}）"
        ),
        "",
        "## 核查明细",
        "",
    ]
    if not summary.findings:
        lines.append("本次管线快照与前期及临床试验库状态一致，未发现终止滞后、降期或静默移除资产。")
    else:
        lines.append("| 类型 | 严重度 | 资产名称 | 关联试验 | 说明 |")
        lines.append("| :--- | :--- | :--- | :--- | :--- |")
        for f in summary.findings:
            ncts = ", ".join(f.stale_nct_ids) if f.stale_nct_ids else "—"
            lines.append(
                f"| `{f.finding_type}` | `{f.severity}` | {f.asset_name} | {ncts} | {f.detail} |"
            )
    lines.append("")
    return "\n".join(lines)


def save_pipeline_reconcile_report(
    summary: PipelineReconcileSummary,
    output_dir: Path,
) -> Path:
    """Persist the Markdown reconciliation report and return its output path."""
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_period = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in summary.period)
    out_path = output_dir / f"pipeline_reconcile_{summary.company_code}_{safe_period}.md"
    out_path.write_text(render_pipeline_reconcile_markdown(summary), encoding="utf-8")
    return out_path
