import asyncio
import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs import service as drug_service
from src.drugs.constants import EntityType, ReviewStatus
from src.drugs.models import EntityAlias, Organization
from src.ingestion import service as ingestion_service
from src.ingestion.constants import SyncStatus
from src.ingestion.http import request_json_with_retry
from src.ingestion.models import DataSource, SyncRun
from src.intelligence.constants import DocType, EventSeverity, EventType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent
from src.models import utc_now

logger = logging.getLogger(__name__)

SOURCE_CODE = "sec_edgar"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_DOC_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_no_nodash}/{doc}"
SEC_USER_AGENT = "PharmIntelligence/0.1 (contact@pharm-intelligence.local)"

DEFAULT_ONCOLOGY_CIKS: tuple[tuple[str, str], ...] = (
    ("0000310158", "Merck & Co."),
    ("0000901832", "AstraZeneca"),
    ("0001651308", "BeiGene / BeOne Medicines"),
    ("0001682852", "Moderna"),
    ("0001628171", "Revolution Medicines"),
    ("0001801198", "Legend Biotech"),
    ("0001599298", "Summit Therapeutics"),
)

TARGET_FORMS = frozenset({"8-K", "6-K", "10-Q"})

ProgressCallback = Callable[[str], None]


@dataclass(slots=True)
class SecEdgarSummary:
    """Outcome summary for an SEC EDGAR synchronization run."""

    status: SyncStatus
    run_id: int
    window_from: date
    window_to: date | None
    ciks_checked: int = 0
    filings_inserted: int = 0
    events_generated: int = 0
    error: str | None = None


def _sec_fingerprint(accession_no: str) -> str:
    return hashlib.sha256(f"SEC_FILING|{accession_no}".encode()).hexdigest()


def _parse_sec_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return datetime.strptime(raw.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


async def run_sec_edgar_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    days: int | None = 90,
    date_from: date | None = None,
    date_to: date | None = None,
    ciks: list[str] | None = None,
    backoff_base: float = 1.0,
    progress: ProgressCallback | None = None,
) -> SecEdgarSummary:
    """Fetch recent 8-K/6-K/10-Q filings for tracked oncology biopharma companies."""
    emit = progress or (lambda _msg: None)
    semaphore = asyncio.Semaphore(2)
    sec_headers = {"User-Agent": SEC_USER_AGENT}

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
    target_ciks = (
        [(c.zfill(10), c.zfill(10)) for c in ciks] if ciks else list(DEFAULT_ONCOLOGY_CIKS)
    )

    fetched_items: list[dict[str, Any]] = []
    try:
        for cik_padded, fallback_name in target_ciks:
            url = SEC_SUBMISSIONS_URL.format(cik=cik_padded)
            data = await request_json_with_retry(
                client,
                url,
                headers=sec_headers,
                semaphore=semaphore,
                backoff_base=backoff_base,
            )
            company_name = str(data.get("name") or fallback_name).strip()
            recent = (data.get("filings") or {}).get("recent") or {}
            forms = recent.get("form") or []
            dates = recent.get("filingDate") or []
            accessions = recent.get("accessionNumber") or []
            docs = recent.get("primaryDocument") or []
            descs = recent.get("primaryDocDescription") or []

            cik_int = str(int(cik_padded))
            for idx, form in enumerate(forms):
                if form not in TARGET_FORMS:
                    continue
                fdate = _parse_sec_date(dates[idx] if idx < len(dates) else None)
                if fdate is None or fdate < window_from or fdate > end_date:
                    continue
                acc = str(accessions[idx]) if idx < len(accessions) else ""
                doc_name = str(docs[idx]) if idx < len(docs) else ""
                desc_text = str(descs[idx]) if idx < len(descs) else form
                if not acc:
                    continue
                doc_url = SEC_DOC_URL.format(
                    cik_int=cik_int,
                    acc_no_nodash=acc.replace("-", ""),
                    doc=doc_name,
                )
                fetched_items.append(
                    {
                        "cik": cik_padded,
                        "company_name": company_name,
                        "form": form,
                        "filing_date": fdate,
                        "accession": acc,
                        "description": desc_text or form,
                        "url": doc_url,
                    }
                )
    except Exception as exc:
        logger.exception("SEC EDGAR sync failed")
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(
                session, run, status=SyncStatus.FAILED, error_message=f"{type(exc).__name__}: {exc}"
            )
            await session.commit()
        return SecEdgarSummary(
            status=SyncStatus.FAILED,
            run_id=run_id,
            window_from=window_from,
            window_to=window_to,
            error=f"{type(exc).__name__}: {exc}",
        )

    inserted = 0
    events_created = 0

    async with session_factory() as session:
        existing_docs: set[str] = set(
            (
                await session.execute(
                    select(EvidenceDoc.external_id).where(
                        EvidenceDoc.doc_type == DocType.SEC_FILING
                    )
                )
            ).scalars()
        )
        known_fps: set[str] = set((await session.execute(select(RdEvent.fingerprint))).scalars())

        org_by_cik: dict[str, int] = {}
        org_by_norm: dict[str, int] = {}
        for org in (await session.execute(select(Organization))).scalars():
            if org.sec_cik:
                org_by_cik[org.sec_cik] = org.id
            org_by_norm[drug_service.normalize_alias_key(org.name)] = org.id

        # Load drug aliases for quick mention scanning in filing descriptions
        alias_rows = (
            await session.execute(
                select(EntityAlias.alias, EntityAlias.entity_id).where(
                    EntityAlias.entity_type == EntityType.DRUG
                )
            )
        ).all()

        for item in fetched_items:
            acc = item["accession"]
            if acc in existing_docs:
                continue

            title = f"[{item['form']}] {item['company_name']}: {item['description']}"
            pub_dt = datetime(
                item["filing_date"].year,
                item["filing_date"].month,
                item["filing_date"].day,
                tzinfo=UTC,
            )
            doc = EvidenceDoc(
                doc_type=DocType.SEC_FILING,
                source_name=f"SEC EDGAR ({item['form']})",
                external_id=acc,
                title=title,
                published_at=pub_dt,
                url=item["url"][:512],
                evidence_tier=EvidenceTier.L3,
                is_preprint=False,
                extra_meta={"cik": item["cik"], "form": item["form"]},
            )
            session.add(doc)
            await session.flush()
            existing_docs.add(acc)
            inserted += 1

            org_id = org_by_cik.get(item["cik"]) or org_by_norm.get(
                drug_service.normalize_alias_key(item["company_name"])
            )
            if org_id is not None:
                session.add(
                    DocEntityLink(
                        doc_type=DocType.SEC_FILING,
                        doc_id=doc.id,
                        entity_type=EntityType.ORGANIZATION,
                        entity_id=org_id,
                        relation_role="FILER",
                        extracted_by="SEC_CIK",
                    )
                )

            matched_drug_id: int | None = None
            desc_lower = title.lower()
            for alias_text, did in alias_rows:
                if len(alias_text) >= 5 and alias_text.lower() in desc_lower:
                    matched_drug_id = did
                    session.add(
                        DocEntityLink(
                            doc_type=DocType.SEC_FILING,
                            doc_id=doc.id,
                            entity_type=EntityType.DRUG,
                            entity_id=did,
                            relation_role="MENTIONED",
                            extracted_by="SEC_TEXT_MATCH",
                        )
                    )
                    break

            # Emit L3 discovery event for 8-K / 6-K material filings
            if item["form"] in ("8-K", "6-K"):
                fp = _sec_fingerprint(acc)
                if fp not in known_fps:
                    session.add(
                        RdEvent(
                            event_type=EventType.DISCOVERY,
                            severity=EventSeverity.P2,
                            title=title,
                            zh_title=f"企业披露：{item['company_name']} 提交 {item['form']}",
                            zh_summary=(
                                f"{item['company_name']} 于 {item['filing_date']} 向 SEC 提交 "
                                f"{item['form']} 文件（{item['description']}）。"
                            ),
                            event_date=item["filing_date"],
                            drug_id=matched_drug_id,
                            evidence_doc_id=doc.id,
                            evidence_tier=EvidenceTier.L3,
                            source_url=item["url"][:512],
                            fingerprint=fp,
                            review_status=ReviewStatus.AUTO,
                        )
                    )
                    known_fps.add(fp)
                    events_created += 1

        run = await session.get(SyncRun, run_id)
        run.records_fetched = len(fetched_items)
        run.records_inserted = inserted
        run.events_generated = events_created
        await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
        if window_to is None:
            source = await session.get(DataSource, source_id)
            source.last_synced_at = started_at
        await session.commit()

    emit(
        f"SEC EDGAR sync complete: ciks={len(target_ciks)} fetched={len(fetched_items)} "
        f"inserted={inserted} events={events_created}"
    )
    return SecEdgarSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        window_from=window_from,
        window_to=window_to,
        ciks_checked=len(target_ciks),
        filings_inserted=inserted,
        events_generated=events_created,
    )
