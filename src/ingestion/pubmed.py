import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import case, desc, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import ReviewStatus
from src.ingestion import service as ingestion_service
from src.ingestion.config import ingestion_settings
from src.ingestion.constants import SyncStatus
from src.ingestion.http import request_json_with_retry
from src.ingestion.models import DataSource, SyncRun
from src.intelligence.constants import DocType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc
from src.trials.models import ClinicalTrial, TrialDrug

logger = logging.getLogger(__name__)

SOURCE_CODE = "pubmed_pmc"
ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
ESUMMARY_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
PUBMED_ARTICLE_URL = "https://pubmed.ncbi.nlm.nih.gov/{pmid}/"

PREPRINT_SOURCES = ("biorxiv", "medrxiv", "research square", "ssrn", "preprints")

ProgressCallback = Callable[[str], None]


@dataclass(slots=True)
class PubMedSummary:
    """Outcome summary for a PubMed synchronization run."""

    status: SyncStatus
    run_id: int
    trials_checked: int = 0
    articles_fetched: int = 0
    docs_inserted: int = 0
    links_created: int = 0
    error: str | None = None


def _parse_pubdate(raw: str | None) -> datetime | None:
    if not raw:
        return None
    cleaned = raw.strip()
    for fmt in ("%Y %b %d", "%Y %b", "%Y-%m-%d", "%Y"):
        try:
            parts = cleaned.split()[:3]
            candidate = " ".join(parts) if fmt.startswith("%Y %b") else parts[0]
            return datetime.strptime(candidate, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _is_preprint(summary_item: dict[str, Any]) -> bool:
    pubtypes = [str(x).lower() for x in (summary_item.get("pubtype") or [])]
    if any("preprint" in pt for pt in pubtypes):
        return True
    source = str(summary_item.get("source") or summary_item.get("fulljournalname") or "").lower()
    return any(p in source for p in PREPRINT_SOURCES)


def _with_api_key(params: dict[str, Any]) -> dict[str, Any]:
    if ingestion_settings.NCBI_API_KEY:
        return {**params, "api_key": ingestion_settings.NCBI_API_KEY}
    return params


async def run_pubmed_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    limit: int = 50,
    retmax_per_trial: int = 5,
    request_delay: float = 0.35,
    backoff_base: float = 1.0,
    progress: ProgressCallback | None = None,
) -> PubMedSummary:
    """Fetch PubMed citations matching high-priority oncology NCT IDs and link to trials/drugs."""
    emit = progress or (lambda _msg: None)
    semaphore = asyncio.Semaphore(2 if not ingestion_settings.NCBI_API_KEY else 6)

    async with session_factory() as session:
        source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
        if source is None:
            raise RuntimeError(
                f"Data source '{SOURCE_CODE}' is not registered; run `seed-sources` first."
            )

        checked_set = set((source.extra_meta or {}).get("checked_ncts") or [])

        priority_expr = case((ClinicalTrial.phase.like("%PHASE3%"), 1), else_=0)
        trial_stmt = select(ClinicalTrial).order_by(
            desc(ClinicalTrial.has_results),
            desc(priority_expr),
            desc(ClinicalTrial.last_update_posted_date),
            ClinicalTrial.id,
        )
        trials: list[ClinicalTrial] = []
        for row in (await session.execute(trial_stmt)).scalars():
            if row.nct_id in checked_set:
                continue
            trials.append(row)
            if len(trials) >= limit:
                break

        trial_ids = [t.id for t in trials]
        drugs_by_trial: dict[int, list[int]] = {tid: [] for tid in trial_ids}
        if trial_ids:
            for tid, did in (
                await session.execute(
                    select(TrialDrug.clinical_trial_id, TrialDrug.drug_id).where(
                        TrialDrug.clinical_trial_id.in_(trial_ids)
                    )
                )
            ).all():
                drugs_by_trial[tid].append(did)

        run = await ingestion_service.start_sync_run(
            session, source, {"limit": limit, "trials": len(trials)}
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    if not trials:
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
            await session.commit()
        emit("No unchecked trials for PubMed sync.")
        return PubMedSummary(status=SyncStatus.SUCCESS, run_id=run_id)

    # Step 1: esearch per NCT ID (bounded concurrency + optional polite delay)
    pmids_by_trial: dict[int, list[str]] = {}
    all_pmids: list[str] = []
    seen_pmids: set[str] = set()

    async def _search_trial(trial: ClinicalTrial) -> None:
        if request_delay > 0:
            await asyncio.sleep(request_delay)
        data = await request_json_with_retry(
            client,
            ESEARCH_URL,
            params=_with_api_key(
                {
                    "db": "pubmed",
                    "term": f"{trial.nct_id}[si]",
                    "retmax": retmax_per_trial,
                    "retmode": "json",
                }
            ),
            semaphore=semaphore,
            backoff_base=backoff_base,
        )
        id_list = [str(x) for x in (data.get("esearchresult") or {}).get("idlist") or []]
        pmids_by_trial[trial.id] = id_list
        for pmid in id_list:
            if pmid not in seen_pmids:
                seen_pmids.add(pmid)
                all_pmids.append(pmid)

    try:
        async with asyncio.TaskGroup() as tg:
            for trial in trials:
                tg.create_task(_search_trial(trial))

        # Step 2: batch esummary (50 PMIDs per call)
        summaries_by_pmid: dict[str, dict[str, Any]] = {}
        for idx in range(0, len(all_pmids), 50):
            batch_ids = all_pmids[idx : idx + 50]
            if request_delay > 0:
                await asyncio.sleep(request_delay)
            sum_data = await request_json_with_retry(
                client,
                ESUMMARY_URL,
                params=_with_api_key(
                    {
                        "db": "pubmed",
                        "id": ",".join(batch_ids),
                        "retmode": "json",
                    }
                ),
                semaphore=semaphore,
                backoff_base=backoff_base,
            )
            result_block = sum_data.get("result") or {}
            for pmid in batch_ids:
                if pmid in result_block and isinstance(result_block[pmid], dict):
                    summaries_by_pmid[pmid] = result_block[pmid]
    except Exception as exc:
        logger.exception("PubMed sync failed")
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(
                session, run, status=SyncStatus.FAILED, error_message=f"{type(exc).__name__}: {exc}"
            )
            await session.commit()
        return PubMedSummary(
            status=SyncStatus.FAILED,
            run_id=run_id,
            error=f"{type(exc).__name__}: {exc}",
        )

    docs_inserted = 0
    links_created = 0

    async with session_factory() as session:
        existing_docs: dict[str, EvidenceDoc] = {}
        if all_pmids:
            for doc in (
                await session.execute(
                    select(EvidenceDoc).where(
                        EvidenceDoc.doc_type.in_([DocType.PUBMED, DocType.PREPRINT]),
                        EvidenceDoc.external_id.in_(all_pmids),
                    )
                )
            ).scalars():
                existing_docs[doc.external_id] = doc

        existing_links: set[tuple[str, int, str, int]] = set(
            (
                await session.execute(
                    select(
                        DocEntityLink.doc_type,
                        DocEntityLink.doc_id,
                        DocEntityLink.entity_type,
                        DocEntityLink.entity_id,
                    ).where(DocEntityLink.doc_type.in_([DocType.PUBMED, DocType.PREPRINT]))
                )
            ).all()
        )

        for pmid, item in summaries_by_pmid.items():
            if pmid in existing_docs:
                continue
            preprint = _is_preprint(item)
            doc_type = DocType.PREPRINT if preprint else DocType.PUBMED
            journal = str(item.get("source") or item.get("fulljournalname") or "PubMed").strip()
            pub_dt = _parse_pubdate(item.get("pubdate") or item.get("epubdate"))
            title = str(item.get("title") or f"PubMed {pmid}").strip()
            doc = EvidenceDoc(
                doc_type=doc_type,
                source_name=journal[:128],
                external_id=pmid,
                title=title,
                published_at=pub_dt,
                url=PUBMED_ARTICLE_URL.format(pmid=pmid),
                evidence_tier=EvidenceTier.L2,
                is_preprint=preprint,
                extra_meta={
                    "authors": [a.get("name") for a in (item.get("authors") or [])[:5]],
                    "pubtype": item.get("pubtype") or [],
                },
            )
            session.add(doc)
            await session.flush()
            existing_docs[pmid] = doc
            docs_inserted += 1

        for trial in trials:
            for pmid in pmids_by_trial.get(trial.id, []):
                doc = existing_docs.get(pmid)
                if doc is None:
                    continue

                targets_to_link: list[tuple[str, int, str]] = [
                    ("CLINICAL_TRIAL", trial.id, "CITES_TRIAL")
                ]
                for did in drugs_by_trial.get(trial.id, []):
                    targets_to_link.append(("DRUG", did, "EVALUATES_DRUG"))

                for entity_type, entity_id, role in targets_to_link:
                    lkey = (doc.doc_type, doc.id, entity_type, entity_id)
                    if lkey in existing_links:
                        continue
                    session.add(
                        DocEntityLink(
                            doc_type=doc.doc_type,
                            doc_id=doc.id,
                            entity_type=entity_type,
                            entity_id=entity_id,
                            relation_role=role,
                            confidence=1.0,
                            extracted_by="PUBMED_SI_NCT",
                            review_status=ReviewStatus.AUTO,
                        )
                    )
                    existing_links.add(lkey)
                    links_created += 1

        # Record checked NCT IDs in source.extra_meta to avoid re-querying zero-hit trials.
        source = await session.get(DataSource, source_id)
        meta = dict(source.extra_meta or {})
        updated_checked = sorted(checked_set | {t.nct_id for t in trials})
        meta["checked_ncts"] = updated_checked
        source.extra_meta = meta
        source.last_synced_at = started_at

        run = await session.get(SyncRun, run_id)
        run.records_fetched = len(summaries_by_pmid)
        run.records_inserted = docs_inserted
        await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
        await session.commit()

    emit(
        f"PubMed sync complete: trials_checked={len(trials)} articles={len(summaries_by_pmid)} "
        f"docs_inserted={docs_inserted} links_created={links_created}"
    )
    return PubMedSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        trials_checked=len(trials),
        articles_fetched=len(summaries_by_pmid),
        docs_inserted=docs_inserted,
        links_created=links_created,
    )
