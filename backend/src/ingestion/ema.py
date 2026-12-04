import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.approvals.constants import RegulatoryAgency
from src.approvals.models import RegulatoryApproval
from src.drugs import service as drug_service
from src.drugs.constants import EntityType, ReviewStatus, higher_phase
from src.drugs.models import Drug, EntityAlias
from src.ingestion import service as ingestion_service
from src.ingestion.constants import SyncStatus
from src.ingestion.models import DataSource, SyncRun
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.models import RdEvent

logger = logging.getLogger(__name__)

SOURCE_CODE = "ema_medicines"
EMA_MEDICINES_JSON_URL = (
    "https://www.ema.europa.eu/en/documents/report/medicines-output-medicines_json-report_en.json"
)

ONCOLOGY_KEYWORDS: tuple[str, ...] = (
    "cancer",
    "carcinoma",
    "tumor",
    "tumour",
    "leukemia",
    "leukaemia",
    "lymphoma",
    "myeloma",
    "melanoma",
    "sarcoma",
    "glioma",
    "neoplasm",
    "oncolog",
    "malignan",
    "antineoplastic",
)

ProgressCallback = Callable[[str], None]


@dataclass(slots=True)
class EmaSummary:
    """Outcome summary for an EMA Medicines Data bulk sync run."""

    status: SyncStatus
    run_id: int
    records_scanned: int = 0
    matched_oncology: int = 0
    inserted: int = 0
    updated: int = 0
    events_created: int = 0
    error: str | None = None


def _first_value(item: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        val = item.get(key)
        if val is not None and str(val).strip() != "":
            return val
    return None


def _parse_ema_date(raw: Any) -> date | None:
    if not raw:
        return None
    text = str(raw).strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _is_truthy_flag(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return False
    return str(raw).strip().lower() in {"yes", "true", "1", "y"}


def _is_human_medicine(item: dict[str, Any]) -> bool:
    category = _first_value(item, "category", "Category")
    if category is None:
        return True
    return "human" in str(category).lower()


def _is_oncology_ema_record(item: dict[str, Any], matched_drug_id: int | None) -> bool:
    if matched_drug_id is not None:
        return True
    atc = str(_first_value(item, "atc_code_human", "ATC code") or "").strip().upper()
    if atc.startswith(("L01", "L02")):
        return True
    indication = str(
        _first_value(
            item,
            "therapeutic_indication",
            "Therapeutic indication",
            "therapeutic_area_mesh",
            "Therapeutic area",
        )
        or ""
    ).lower()
    return any(kw in indication for kw in ONCOLOGY_KEYWORDS)


def _parse_ema_bytes(raw_bytes: bytes) -> list[dict[str, Any]]:
    data = json.loads(raw_bytes.decode("utf-8"))
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        items = data.get("results") or data.get("data") or []
        return [item for item in items if isinstance(item, dict)]
    return []


def _match_drug_id(names: list[str], alias_map: dict[str, int]) -> int | None:
    for name in names:
        key = drug_service.normalize_alias_key(name)
        if key and key in alias_map:
            return alias_map[key]
    return None


def _ema_fingerprint(app_num: str, sub_num: str) -> str:
    return f"ema:{app_num}:{sub_num}"


async def run_ema_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    local_file: Path | None = None,
    progress: ProgressCallback | None = None,
) -> EmaSummary:
    """Sync EU oncology drug authorisations from EMA Medicines Data JSON."""
    emit = progress or (lambda _msg: None)

    async with session_factory() as session:
        source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
        if source is None:
            raise RuntimeError(
                f"Data source '{SOURCE_CODE}' is not registered; run `seed-sources` first."
            )
        run = await ingestion_service.start_sync_run(
            session, source, {"local_file": str(local_file) if local_file else None}
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    try:
        if local_file is not None:
            raw_bytes = await asyncio.to_thread(local_file.read_bytes)
        else:
            emit("Downloading EMA Medicines Data JSON report...")
            resp = await client.get(EMA_MEDICINES_JSON_URL, follow_redirects=True, timeout=120.0)
            resp.raise_for_status()
            raw_bytes = resp.content

        records = _parse_ema_bytes(raw_bytes)
    except Exception as exc:
        logger.exception("EMA Medicines Data sync failed")
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(
                session,
                run,
                status=SyncStatus.FAILED,
                error_message=f"{type(exc).__name__}: {exc}",
            )
            await session.commit()
        return EmaSummary(
            status=SyncStatus.FAILED,
            run_id=run_id,
            error=f"{type(exc).__name__}: {exc}",
        )

    matched_oncology = 0
    inserted = 0
    updated = 0
    events_created = 0

    async with session_factory() as session:
        alias_map: dict[str, int] = {}
        for row in (
            await session.execute(
                select(EntityAlias).where(EntityAlias.entity_type == EntityType.DRUG)
            )
        ).scalars():
            alias_map[row.normalized_key] = row.entity_id
        for drug in (await session.execute(select(Drug))).scalars():
            alias_map.setdefault(drug_service.normalize_alias_key(drug.canonical_name), drug.id)

        existing_approvals: dict[tuple[str, str, str | None], RegulatoryApproval] = {}
        for app_row in (
            await session.execute(
                select(RegulatoryApproval).where(RegulatoryApproval.agency == RegulatoryAgency.EMA)
            )
        ).scalars():
            existing_approvals[
                (app_row.agency, app_row.application_number, app_row.submission_number)
            ] = app_row

        known_fingerprints: set[str] = set(
            (await session.execute(select(RdEvent.fingerprint))).scalars()
        )

        for item in records:
            if not _is_human_medicine(item):
                continue

            app_raw = _first_value(item, "ema_product_number", "Product number")
            if app_raw is None:
                continue
            app_num = str(app_raw).strip()[:64]
            if not app_num:
                continue

            brand_name = _first_value(item, "name_of_medicine", "Medicine name")
            inn_name = _first_value(
                item,
                "international_non_proprietary_name_common_name",
                "International non-proprietary name (INN) / common name",
            )
            active_sub = _first_value(item, "active_substance", "Active substance")
            generic_name = inn_name or active_sub

            candidate_names = [
                str(n).strip()
                for n in (inn_name, active_sub, brand_name)
                if n is not None and str(n).strip()
            ]
            drug_id = _match_drug_id(candidate_names, alias_map)
            if not _is_oncology_ema_record(item, drug_id):
                continue

            matched_oncology += 1
            status_raw = _first_value(item, "medicine_status", "Authorisation status")
            sub_num = (str(status_raw or "INITIAL")).strip().upper()[:32] or "INITIAL"

            is_orphan = _is_truthy_flag(_first_value(item, "orphan_medicine", "Orphan medicine"))
            is_conditional = _is_truthy_flag(
                _first_value(item, "conditional_approval", "Conditional approval")
            )
            is_accelerated = _is_truthy_flag(
                _first_value(item, "accelerated_assessment", "Accelerated assessment")
            )
            if is_orphan:
                approval_type = "EMA_ORPHAN"
            elif is_conditional:
                approval_type = "EMA_CONDITIONAL"
            else:
                approval_type = f"EMA_{sub_num}"[:64]

            approval_date = _parse_ema_date(
                _first_value(
                    item,
                    "marketing_authorisation_date",
                    "Date of issue of marketing authorisation",
                )
            )
            indication = _first_value(
                item,
                "therapeutic_indication",
                "Therapeutic indication",
                "therapeutic_area_mesh",
                "Therapeutic area",
            )
            source_url = _first_value(item, "medicine_url", "URL")
            mah = _first_value(
                item,
                "marketing_authorisation_developer_applicant_holder",
                "Marketing authorisation holder",
            )
            atc_code = _first_value(item, "atc_code_human", "ATC code")

            is_authorised = "AUTHORIS" in sub_num
            if drug_id is not None and is_authorised:
                drug = await session.get(Drug, drug_id)
                if drug is not None:
                    drug.highest_phase = higher_phase(drug.highest_phase, "APPROVED")

            key = (RegulatoryAgency.EMA.value, app_num, sub_num)
            existing_app = existing_approvals.get(key)
            if existing_app is None:
                approval = RegulatoryApproval(
                    drug_id=drug_id,
                    agency=RegulatoryAgency.EMA,
                    application_number=app_num,
                    submission_number=sub_num,
                    brand_name=str(brand_name).strip()[:255] if brand_name else None,
                    generic_name=(str(generic_name).strip()[:255] if generic_name else None),
                    approval_type=approval_type,
                    indication_summary=(str(indication).strip()[:1000] if indication else None),
                    approval_date=approval_date,
                    is_oncology=True,
                    source_url=str(source_url).strip()[:512] if source_url else None,
                    extra_meta={
                        "atc_code": str(atc_code).strip() if atc_code else None,
                        "orphan_medicine": is_orphan,
                        "conditional_approval": is_conditional,
                        "accelerated_assessment": is_accelerated,
                        "mah": str(mah).strip() if mah else None,
                        "medicine_status": str(status_raw).strip() if status_raw else None,
                    },
                )
                session.add(approval)
                existing_approvals[key] = approval
                inserted += 1
            elif existing_app.drug_id is None and drug_id is not None:
                existing_app.drug_id = drug_id
                updated += 1

            if is_authorised:
                fp = _ema_fingerprint(app_num, sub_num)
                if fp not in known_fingerprints:
                    display_drug = str(generic_name or brand_name or app_num).strip()
                    date_text = approval_date.isoformat() if approval_date else "未知日期"
                    session.add(
                        RdEvent(
                            event_type=EventType.APPROVAL,
                            severity=EventSeverity.P0,
                            title=f"EMA {approval_type}: {display_drug} ({app_num})",
                            zh_title=f"EMA 批准 {display_drug}（{app_num}）",
                            zh_summary=(
                                f"{display_drug}（商品名：{brand_name or '-'}，持有人："
                                f"{mah or '-'}）于 {date_text} 获 EMA 批准"
                                f"（{approval_type}）。"
                            ),
                            event_date=approval_date,
                            drug_id=drug_id,
                            evidence_tier=EvidenceTier.L1,
                            source_url=(str(source_url).strip()[:512] if source_url else None),
                            fingerprint=fp,
                            review_status=ReviewStatus.AUTO,
                            extra_meta={
                                "application_number": app_num,
                                "submission_number": sub_num,
                                "orphan_medicine": is_orphan,
                                "conditional_approval": is_conditional,
                            },
                        )
                    )
                    known_fingerprints.add(fp)
                    events_created += 1

        run = await session.get(SyncRun, run_id)
        run.records_fetched = len(records)
        run.records_inserted = inserted
        run.records_updated = updated
        run.events_generated = events_created
        await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
        source = await session.get(DataSource, source_id)
        source.last_synced_at = started_at
        await session.commit()

    emit(
        f"EMA sync complete: scanned={len(records)} oncology={matched_oncology} "
        f"inserted={inserted} updated={updated} events={events_created}"
    )
    return EmaSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        records_scanned=len(records),
        matched_oncology=matched_oncology,
        inserted=inserted,
        updated=updated,
        events_created=events_created,
    )
