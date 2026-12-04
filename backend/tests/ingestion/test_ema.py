import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.approvals.constants import RegulatoryAgency
from src.approvals.models import RegulatoryApproval
from src.drugs.constants import DrugModality
from src.drugs.models import Drug
from src.ingestion.constants import SyncStatus
from src.ingestion.ema import run_ema_sync
from src.ingestion.seeder import seed_sources_from_excel
from src.intelligence.constants import EventSeverity, EvidenceTier
from src.intelligence.models import RdEvent

EMA_FIXTURE_PAYLOAD = [
    {
        "category": "Human",
        "name_of_medicine": "Tagrisso",
        "ema_product_number": "EMEA/H/C/004124",
        "medicine_status": "Authorised",
        "international_non_proprietary_name_common_name": "osimertinib",
        "active_substance": "osimertinib mesilate",
        "atc_code_human": "L01EB04",
        "therapeutic_indication": (
            "Treatment of adult patients with locally advanced or metastatic "
            "EGFR T790M mutation-positive non-small-cell lung cancer."
        ),
        "marketing_authorisation_date": "02/02/2016",
        "orphan_medicine": "Yes",
        "conditional_approval": "No",
        "accelerated_assessment": "Yes",
        "marketing_authorisation_developer_applicant_holder": "AstraZeneca AB",
        "medicine_url": "https://www.ema.europa.eu/en/medicines/human/EPAR/tagrisso",
    },
    {
        "category": "Veterinary",
        "name_of_medicine": "VetOnco",
        "ema_product_number": "EMEA/V/C/009999",
        "medicine_status": "Authorised",
        "international_non_proprietary_name_common_name": "vetdrug",
        "atc_code_human": "QL01XX99",
        "therapeutic_indication": "Canine mast cell tumour.",
        "marketing_authorisation_date": "15/05/2020",
    },
    {
        "category": "Human",
        "name_of_medicine": "CalmPlus",
        "ema_product_number": "EMEA/H/C/008888",
        "medicine_status": "Authorised",
        "international_non_proprietary_name_common_name": "diazepam",
        "atc_code_human": "N05BA01",
        "therapeutic_indication": "Short-term relief of severe anxiety.",
        "marketing_authorisation_date": "10/03/2021",
    },
]


class FakeEmaApi:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        return httpx.Response(200, json=EMA_FIXTURE_PAYLOAD)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
async def seeded_ema(session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))
        session.add(
            Drug(
                canonical_name="Osimertinib",
                modality=DrugModality.SMALL_MOLECULE,
                highest_phase="PHASE3",
            )
        )
        await session.commit()


@pytest.mark.usefixtures("seeded_ema")
async def test_ema_sync_filters_oncology_links_drug_and_is_idempotent(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    fake = FakeEmaApi()
    async with fake.client() as client:
        first = await run_ema_sync(session_factory, client)
        assert first.status is SyncStatus.SUCCESS
        assert first.records_scanned == 3
        assert first.matched_oncology == 1
        assert first.inserted == 1
        assert first.events_created == 1

        # Re-run must be idempotent
        second = await run_ema_sync(session_factory, client)
        assert second.status is SyncStatus.SUCCESS
        assert second.inserted == 0
        assert second.events_created == 0

    async with session_factory() as session:
        approvals = list(
            (
                await session.execute(
                    select(RegulatoryApproval).where(
                        RegulatoryApproval.agency == RegulatoryAgency.EMA
                    )
                )
            ).scalars()
        )
        assert len(approvals) == 1
        app = approvals[0]
        assert app.application_number == "EMEA/H/C/004124"
        assert app.approval_type == "EMA_ORPHAN"
        assert app.approval_date == date(2016, 2, 2)
        assert app.drug_id is not None
        assert app.extra_meta["orphan_medicine"] is True
        assert app.extra_meta["atc_code"] == "L01EB04"

        drug = (
            await session.execute(select(Drug).where(Drug.canonical_name == "Osimertinib"))
        ).scalar_one()
        assert drug.highest_phase == "APPROVED"

        events = list((await session.execute(select(RdEvent))).scalars())
        assert len(events) == 1
        assert events[0].evidence_tier == EvidenceTier.L1
        assert events[0].severity == EventSeverity.P0


@pytest.mark.usefixtures("seeded_ema")
async def test_ema_sync_local_file_mode(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    local_json = tmp_path / "ema.json"
    local_json.write_text(json.dumps(EMA_FIXTURE_PAYLOAD), encoding="utf-8")

    fake = FakeEmaApi()
    async with fake.client() as client:
        summary = await run_ema_sync(session_factory, client, local_file=local_json)

    assert summary.status is SyncStatus.SUCCESS
    assert summary.inserted == 1
    assert summary.events_created == 1
    assert fake.calls == []
