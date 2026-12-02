import asyncio
import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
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
from src.ingestion.config import ingestion_settings
from src.ingestion.constants import SyncStatus
from src.ingestion.http import request_json_with_retry
from src.ingestion.models import DataSource, SyncRun
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.models import RdEvent
from src.models import utc_now

logger = logging.getLogger(__name__)

SOURCE_CODE = "openfda_drugsfda"
OPENFDA_DRUGSFDA_URL = "https://api.fda.gov/drug/drugsfda.json"
DRUGSFDA_PAGE_URL = "https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo={appl_no}"

ONCOLOGY_EPC_KEYWORDS: tuple[str, ...] = (
    "antineoplastic",
    "kinase inhibitor",
    "programmed death",
    "pd-1",
    "pd-l1",
    "ctla-4",
    "antibody-drug",
    "cytolytic antibody",
    "oncol",
    "parp",
    "bcl-2",
    "checkpoint",
    "alk",
    "egfr",
    "her2",
    "braf",
    "mek ",
    "kras",
    "btk",
    "cd19",
    "cd20",
    "cd38",
    "bcma",
    "proteasome",
    "chimeric antigen",
    "aromatase inhibitor",
    "antiandrogen",
    "immunomodulatory",
    "alkylating",
    "topoisomerase",
    "microtubule inhibitor",
    "vegf",
)

MEANINGFUL_CLASS_CODES: frozenset[str] = frozenset(
    {"EFFICACY", "TYPE 1", "TYPE 2", "TYPE 3", "TYPE 4", "TYPE 5", "NEW INDICATION"}
)

ProgressCallback = Callable[[str], None]


@dataclass(slots=True)
class OpenFdaSummary:
    """Outcome summary for an openFDA Drugs@FDA sync run."""

    status: SyncStatus
    run_id: int
    window_from: date
    window_to: date | None
    fetched: int = 0
    matched_oncology: int = 0
    inserted: int = 0
    updated: int = 0
    events: int = 0
    error: str | None = None


def _parse_fda_date(value: str | None) -> date | None:
    if not value:
        return None
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _extract_candidate_names(result: dict[str, Any]) -> list[str]:
    names: list[str] = []
    openfda = result.get("openfda") or {}
    for key in ("generic_name", "brand_name", "substance_name"):
        for val in openfda.get(key) or []:
            text = str(val).strip()
            if text and text not in names:
                names.append(text)
    for prod in result.get("products") or []:
        if prod.get("brand_name"):
            bn = str(prod["brand_name"]).strip()
            if bn and bn not in names:
                names.append(bn)
        for ing in prod.get("active_ingredients") or []:
            if ing.get("name"):
                iname = str(ing["name"]).strip()
                if iname and iname not in names:
                    names.append(iname)
    return names


def _is_oncology_by_epc(result: dict[str, Any]) -> bool:
    openfda = result.get("openfda") or {}
    epcs = [str(x).lower() for x in (openfda.get("pharm_class_epc") or [])]
    return any(kw in epc for epc in epcs for kw in ONCOLOGY_EPC_KEYWORDS)


def _match_drug_id(
    names: list[str],
    alias_map: dict[str, int],
) -> int | None:
    for name in names:
        norm = drug_service.normalize_alias_key(name)
        if norm and norm in alias_map:
            return alias_map[norm]
        # Also try splitting salt suffixes like "OSIMERTINIB MESYLATE" -> "OSIMERTINIB"
        parts = name.strip().split()
        if len(parts) > 1:
            first_norm = drug_service.normalize_alias_key(parts[0])
            if first_norm and first_norm in alias_map:
                return alias_map[first_norm]
    return None


def _is_meaningful_approval(sub: dict[str, Any]) -> bool:
    if sub.get("submission_status") != "AP":
        return False
    sub_type = (sub.get("submission_type") or "").upper()
    class_code = (sub.get("submission_class_code") or "").upper()
    if sub_type == "ORIG":
        return True
    if sub_type == "SUPPL" and (
        class_code in MEANINGFUL_CLASS_CODES or class_code.startswith("TYPE ")
    ):
        return True
    return False


def _approval_fingerprint(app_num: str, sub_num: str | None) -> str:
    raw = f"APPROVAL|FDA|{app_num}|{sub_num or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def run_openfda_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    days: int | None = 365,
    date_from: date | None = None,
    date_to: date | None = None,
    page_size: int = 100,
    max_pages: int = 20,
    backoff_base: float = 1.0,
    progress: ProgressCallback | None = None,
) -> OpenFdaSummary:
    """Sync FDA NDA/BLA oncology approvals from openFDA Drugs@FDA."""
    emit = progress or (lambda _msg: None)
    semaphore = asyncio.Semaphore(ingestion_settings.MAX_CONCURRENT_REQUESTS)

    async with session_factory() as session:
        source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
        if source is None:
            raise RuntimeError(
                f"Data source '{SOURCE_CODE}' is not registered; run `seed-sources` first."
            )

        window_from, window_to = ingestion_service.resolve_sync_window(
            today=utc_now().date(),
            last_synced_at=source.last_synced_at,
            days=days,
            date_from=date_from,
            date_to=date_to,
        )
        run = await ingestion_service.start_sync_run(
            session,
            source,
            {
                "window_from": window_from.isoformat(),
                "window_to": window_to and window_to.isoformat(),
            },
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    end_date = window_to or utc_now().date()
    search_expr = (
        "(application_number:NDA* OR application_number:BLA*) "
        "AND submissions.submission_status:AP "
        f"AND submissions.submission_status_date:[{window_from.strftime('%Y%m%d')} "
        f"TO {end_date.strftime('%Y%m%d')}]"
    )

    fetched_results: list[dict[str, Any]] = []
    try:
        for page_idx in range(max_pages):
            skip = page_idx * page_size
            try:
                data = await request_json_with_retry(
                    client,
                    OPENFDA_DRUGSFDA_URL,
                    params={"search": search_expr, "limit": page_size, "skip": skip},
                    semaphore=semaphore,
                    backoff_base=backoff_base,
                )
            except httpx.HTTPStatusError as exc:
                # openFDA returns 404 when no results match the date range.
                if exc.response.status_code == 404:
                    break
                raise

            batch = data.get("results") or []
            if not batch:
                break
            fetched_results.extend(batch)
            total_avail = int((data.get("meta") or {}).get("results", {}).get("total") or 0)
            if skip + len(batch) >= total_avail:
                break
    except Exception as exc:
        logger.exception("openFDA sync failed")
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(
                session, run, status=SyncStatus.FAILED, error_message=f"{type(exc).__name__}: {exc}"
            )
            await session.commit()
        return OpenFdaSummary(
            status=SyncStatus.FAILED,
            run_id=run_id,
            window_from=window_from,
            window_to=window_to,
            error=f"{type(exc).__name__}: {exc}",
        )

    inserted = 0
    updated = 0
    matched_oncology = 0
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
                select(RegulatoryApproval).where(RegulatoryApproval.agency == RegulatoryAgency.FDA)
            )
        ).scalars():
            existing_approvals[
                (app_row.agency, app_row.application_number, app_row.submission_number)
            ] = app_row

        known_fingerprints: set[str] = set(
            (await session.execute(select(RdEvent.fingerprint))).scalars()
        )

        for item in fetched_results:
            app_num = (item.get("application_number") or "").strip()
            if not app_num:
                continue

            names = _extract_candidate_names(item)
            drug_id = _match_drug_id(names, alias_map)
            is_epc_oncology = _is_oncology_by_epc(item)
            if drug_id is None and not is_epc_oncology:
                continue

            matched_oncology += 1
            openfda = item.get("openfda") or {}
            brand_name = (openfda.get("brand_name") or [None])[0] or (names[0] if names else None)
            generic_name = (openfda.get("generic_name") or [None])[0]
            unii = (openfda.get("unii") or [None])[0]
            epcs = openfda.get("pharm_class_epc") or []
            appl_digits = "".join(ch for ch in app_num if ch.isdigit())
            fallback_url = DRUGSFDA_PAGE_URL.format(appl_no=appl_digits) if appl_digits else None

            if drug_id is not None:
                drug = await session.get(Drug, drug_id)
                if drug is not None:
                    if unii and not drug.fda_unii:
                        drug.fda_unii = str(unii)[:64]
                    drug.highest_phase = higher_phase(drug.highest_phase, "APPROVED")

            for sub in item.get("submissions") or []:
                if not _is_meaningful_approval(sub):
                    continue
                sub_date = _parse_fda_date(sub.get("submission_status_date"))
                if sub_date is None or sub_date < window_from or sub_date > end_date:
                    continue

                sub_num = str(sub.get("submission_number") or "").strip() or None
                sub_type = sub.get("submission_type")
                class_desc = sub.get("submission_class_code_description") or sub.get(
                    "submission_class_code"
                )
                approval_type = f"{sub_type}:{class_desc}" if class_desc else sub_type

                doc_url = fallback_url
                for doc in sub.get("application_docs") or []:
                    if doc.get("url"):
                        doc_url = str(doc["url"])[:512]
                        break

                key = (RegulatoryAgency.FDA.value, app_num, sub_num)
                existing_app = existing_approvals.get(key)
                if existing_app is None:
                    approval = RegulatoryApproval(
                        drug_id=drug_id,
                        agency=RegulatoryAgency.FDA,
                        application_number=app_num,
                        submission_number=sub_num,
                        brand_name=str(brand_name)[:255] if brand_name else None,
                        generic_name=str(generic_name)[:255] if generic_name else None,
                        approval_type=str(approval_type)[:64] if approval_type else None,
                        indication_summary="; ".join(epcs)[:1000] if epcs else None,
                        approval_date=sub_date,
                        is_oncology=True,
                        source_url=doc_url,
                        extra_meta={
                            "sponsor_name": item.get("sponsor_name"),
                            "review_priority": sub.get("review_priority"),
                        },
                    )
                    session.add(approval)
                    existing_approvals[key] = approval
                    inserted += 1
                else:
                    if existing_app.drug_id is None and drug_id is not None:
                        existing_app.drug_id = drug_id
                        updated += 1

                fp = _approval_fingerprint(app_num, sub_num)
                if fp not in known_fingerprints:
                    display_drug = generic_name or brand_name or app_num
                    session.add(
                        RdEvent(
                            event_type=EventType.APPROVAL,
                            severity=EventSeverity.P0,
                            title=f"FDA {approval_type or 'AP'}: {display_drug} ({app_num})",
                            zh_title=f"FDA 批准 {display_drug}（{app_num}）",
                            zh_summary=(
                                f"{display_drug}（商品名：{brand_name or '-'}，申办方："
                                f"{item.get('sponsor_name') or '-'}）于 {sub_date} 获得 FDA 批准"
                                f"（{approval_type or 'AP'}）。"
                            ),
                            event_date=sub_date,
                            drug_id=drug_id,
                            evidence_tier=EvidenceTier.L1,
                            source_url=doc_url,
                            fingerprint=fp,
                            review_status=ReviewStatus.AUTO,
                            extra_meta={
                                "application_number": app_num,
                                "submission_number": sub_num,
                            },
                        )
                    )
                    known_fingerprints.add(fp)
                    events_created += 1

        run = await session.get(SyncRun, run_id)
        run.records_fetched = len(fetched_results)
        run.records_inserted = inserted
        run.records_updated = updated
        run.events_generated = events_created
        await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
        if window_to is None:
            source = await session.get(DataSource, source_id)
            source.last_synced_at = started_at
        await session.commit()

    emit(
        f"openFDA sync complete: fetched={len(fetched_results)} oncology_apps={matched_oncology} "
        f"inserted={inserted} updated={updated} events={events_created}"
    )
    return OpenFdaSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        window_from=window_from,
        window_to=window_to,
        fetched=len(fetched_results),
        matched_oncology=matched_oncology,
        inserted=inserted,
        updated=updated,
        events=events_created,
    )
