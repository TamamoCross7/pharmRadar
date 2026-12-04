import json
from datetime import date
from pathlib import Path

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import EntityType, ReviewStatus
from src.drugs.models import Drug, EntityAlias
from src.drugs.service import normalize_alias_key
from src.ingestion.constants import SyncStatus
from src.ingestion.hkexnews import (
    HKEX_SEARCH_URL,
    HKEX_STOCKLIST_URL,
    run_hkexnews_sync,
)
from src.ingestion.pharma_watchlist import (
    DEFAULT_WATCHLIST_PATH,
    get_hkex_targets,
    load_pharma_watchlist,
)
from src.ingestion.pipeline_reconcile import (
    PipelineAssetEntry,
    PipelineSnapshotFile,
    reconcile_pipeline_snapshot,
    render_pipeline_reconcile_markdown,
    save_pipeline_reconcile_report,
)
from src.intelligence.constants import DocType, EventSeverity, EventType
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent
from src.trials.models import ClinicalTrial, TrialDrug


def test_get_hkex_targets_from_default_watchlist() -> None:
    entries = load_pharma_watchlist(DEFAULT_WATCHLIST_PATH)
    targets = get_hkex_targets(entries)
    codes = {entry.code for entry in targets}
    assert codes == {"beigene", "hengrui", "innovent", "akeso", "kelun_biotech", "xtalpi"}

    filtered = get_hkex_targets(entries, codes=["innovent", "kelun_biotech"], priorities=["P0"])
    assert [entry.code for entry in filtered] == ["innovent", "kelun_biotech"]


async def test_hkexnews_sync_parsing_filtering_partial_and_idempotency(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    watchlist_file = tmp_path / "watchlist.json"
    watchlist_file.write_text(
        json.dumps(
            {
                "version": 1,
                "companies": [
                    {
                        "code": "innovent",
                        "name": "Innovent Biologics",
                        "zh_name": "信达生物",
                        "market": "HKEX",
                        "country": "CN",
                        "priority": "P0",
                        "hkex_code": "01801",
                        "aliases": ["Innovent", "信达生物"],
                        "enabled": True,
                    },
                    {
                        "code": "akeso",
                        "name": "Akeso, Inc.",
                        "zh_name": "康方生物",
                        "market": "HKEX",
                        "country": "CN",
                        "priority": "P0",
                        "hkex_code": "09926",
                        "aliases": ["Akeso", "康方生物"],
                        "enabled": True,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    fail_akeso = True

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith(HKEX_STOCKLIST_URL):
            return httpx.Response(
                200,
                json=[
                    {"c": "01801", "n": "INNOVENT BIO", "i": 36222},
                    {"c": "09926", "n": "AKESO", "i": 41200},
                ],
            )
        if url.startswith(HKEX_SEARCH_URL):
            stock_id = request.url.params.get("stockId")
            if stock_id == "36222":
                rows = [
                    {
                        "NEWS_ID": "11450001",
                        "STOCK_CODE": "01801",
                        "STOCK_NAME": "INNOVENT BIO",
                        "DATE_TIME": "28/03/2026 18:10",
                        "TITLE": "截至二零二六年三月三十一日止之股份發行人之證券變動月報表",
                        "FILE_LINK": "/listedco/listconews/sehk/2026/0328/monthly.pdf",
                    },
                    {
                        "NEWS_ID": "11450002",
                        "STOCK_CODE": "01801",
                        "STOCK_NAME": "INNOVENT BIO",
                        "DATE_TIME": "29/03/2026 07:30",
                        "TITLE": "自願性公告 — 信迪利單抗聯合療法獲NMPA批准新適應症",
                        "FILE_LINK": "/listedco/listconews/sehk/2026/0329/voluntary.pdf",
                    },
                ]
                return httpx.Response(200, json={"result": json.dumps(rows)})
            if stock_id == "41200":
                if fail_akeso:
                    return httpx.Response(500, json={"error": "upstream error"})
                return httpx.Response(200, json={"result": "null"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        summary1 = await run_hkexnews_sync(
            session_factory,
            client,
            days=30,
            watchlist_path=watchlist_file,
            backoff_base=0.0,
        )

    assert summary1.status is SyncStatus.PARTIAL
    assert summary1.companies_checked == 2
    assert summary1.companies_failed == 1
    assert summary1.filings_fetched == 2
    assert summary1.filings_matched == 1
    assert summary1.filings_inserted == 1
    assert summary1.events_generated == 1

    async with session_factory() as session:
        docs = list(
            (
                await session.execute(
                    select(EvidenceDoc).where(EvidenceDoc.doc_type == DocType.HKEX_FILING)
                )
            ).scalars()
        )
        assert len(docs) == 1
        assert docs[0].external_id == "11450002"
        assert (
            docs[0].url
            == "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0329/voluntary.pdf"
        )

        org_link_count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(DocEntityLink)
                    .where(
                        DocEntityLink.doc_type == DocType.HKEX_FILING,
                        DocEntityLink.entity_type == EntityType.ORGANIZATION,
                        DocEntityLink.relation_role == "FILER",
                    )
                )
            ).scalar_one()
        )
        assert org_link_count == 1

        events = list((await session.execute(select(RdEvent))).scalars())
        assert len(events) == 1
        assert events[0].event_type == EventType.APPROVAL
        assert events[0].severity == EventSeverity.P1

    fail_akeso = False
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        summary2 = await run_hkexnews_sync(
            session_factory,
            client,
            days=30,
            watchlist_path=watchlist_file,
            backoff_base=0.0,
        )

    assert summary2.status is SyncStatus.SUCCESS
    assert summary2.companies_failed == 0
    assert summary2.filings_inserted == 0
    assert summary2.events_generated == 0


async def test_pipeline_reconcile_detects_discontinued_stale_trials_downgrade_and_dropped(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    async with session_factory() as session:
        drug_a = Drug(canonical_name="IBI-A", highest_phase="PHASE2")
        drug_b = Drug(canonical_name="IBI-B", highest_phase="PHASE3")
        drug_c = Drug(canonical_name="IBI-C", highest_phase="PHASE2")
        session.add_all([drug_a, drug_b, drug_c])
        await session.flush()

        for drug in (drug_a, drug_b, drug_c):
            session.add(
                EntityAlias(
                    entity_type=EntityType.DRUG,
                    entity_id=drug.id,
                    alias=drug.canonical_name,
                    normalized_key=normalize_alias_key(drug.canonical_name),
                    alias_type="CODE_NAME",
                )
            )

        trial_a = ClinicalTrial(
            nct_id="NCT00000001",
            brief_title="IBI-A Phase 2 Solid Tumor Study",
            phase="PHASE2",
            overall_status="RECRUITING",
        )
        trial_b = ClinicalTrial(
            nct_id="NCT00000002",
            brief_title="IBI-B Phase 3 NSCLC Study",
            phase="PHASE3",
            overall_status="COMPLETED",
        )
        trial_c = ClinicalTrial(
            nct_id="NCT00000003",
            brief_title="IBI-C Phase 2 Gastric Study",
            phase="PHASE2",
            overall_status="RECRUITING",
        )
        session.add_all([trial_a, trial_b, trial_c])
        await session.flush()

        session.add_all(
            [
                TrialDrug(clinical_trial_id=trial_a.id, drug_id=drug_a.id),
                TrialDrug(clinical_trial_id=trial_b.id, drug_id=drug_b.id),
                TrialDrug(clinical_trial_id=trial_c.id, drug_id=drug_c.id),
            ]
        )
        await session.commit()

    prev_snapshot = PipelineSnapshotFile(
        company_code="innovent",
        company_name="Innovent Biologics",
        period="2025Q4",
        as_of_date=date(2025, 12, 31),
        assets=[
            PipelineAssetEntry(drug_name="IBI-A", phase="PHASE2", status="ACTIVE"),
            PipelineAssetEntry(drug_name="IBI-B", phase="PHASE3", status="ACTIVE"),
            PipelineAssetEntry(drug_name="IBI-C", phase="PHASE2", status="ACTIVE"),
            PipelineAssetEntry(drug_name="IBI-D", phase="PHASE1", status="ACTIVE"),
        ],
    )
    curr_snapshot = PipelineSnapshotFile(
        company_code="innovent",
        company_name="Innovent Biologics",
        period="2026Q1",
        as_of_date=date(2026, 3, 31),
        source_url="https://investor.innoventbio.com/pipeline-2026q1",
        assets=[
            PipelineAssetEntry(drug_name="IBI-A", phase="PHASE2", status="DISCONTINUED"),
            PipelineAssetEntry(drug_name="IBI-B", phase="PHASE2", status="ACTIVE"),
            PipelineAssetEntry(drug_name="IBI-C", phase="PHASE3", status="ACTIVE"),
            PipelineAssetEntry(drug_name="IBI-E", phase="PHASE1", status="ACTIVE"),
        ],
    )

    async with session_factory() as session:
        summary = await reconcile_pipeline_snapshot(
            session,
            curr_snapshot,
            previous_snapshot=prev_snapshot,
            watchlist_path=DEFAULT_WATCHLIST_PATH,
        )
        await session.commit()

    assert summary.assets_checked == 4
    assert summary.matched_drugs == 3
    assert summary.previous_period == "2025Q4"
    assert summary.events_generated == 4

    by_type = {f.finding_type: f for f in summary.findings}
    assert set(by_type.keys()) == {
        "STALE_ACTIVE_TRIAL",
        "PHASE_DOWNGRADE",
        "PHASE_UPGRADE",
        "UNTRACKED_ASSET",
        "DROPPED_FROM_PIPELINE",
    }
    assert by_type["STALE_ACTIVE_TRIAL"].stale_nct_ids == ["NCT00000001"]

    md_text = render_pipeline_reconcile_markdown(summary)
    assert "STALE_ACTIVE_TRIAL" in md_text
    assert "NCT00000001" in md_text
    saved_path = save_pipeline_reconcile_report(summary, tmp_path)
    assert saved_path.exists()

    async with session_factory() as session:
        events = list((await session.execute(select(RdEvent))).scalars())
        assert len(events) == 4
        event_by_type = {ev.event_type: ev for ev in events}
        assert event_by_type[EventType.TRIAL_TERMINATED].review_status == ReviewStatus.PENDING
        assert event_by_type[EventType.DISCOVERY].review_status == ReviewStatus.PENDING
        assert event_by_type[EventType.PHASE_ADVANCE].review_status == ReviewStatus.AUTO

        # Re-running the same snapshot must be idempotent on events and doc links
        summary_rerun = await reconcile_pipeline_snapshot(
            session,
            curr_snapshot,
            previous_snapshot=prev_snapshot,
            watchlist_path=DEFAULT_WATCHLIST_PATH,
        )
        await session.commit()
        assert summary_rerun.events_generated == 0
