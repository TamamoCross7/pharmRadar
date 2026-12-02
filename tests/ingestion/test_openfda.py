from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.approvals.models import RegulatoryApproval
from src.drugs.constants import DrugModality
from src.drugs.models import Drug
from src.ingestion.constants import SyncStatus
from src.ingestion.openfda import run_openfda_sync
from src.ingestion.seeder import seed_sources_from_excel
from src.intelligence.models import RdEvent


class FakeOpenFda:
    def __call__(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "meta": {"results": {"total": 2}},
                "results": [
                    {
                        "application_number": "BLA125514",
                        "sponsor_name": "MERCK SHARP DOHME",
                        "openfda": {
                            "brand_name": ["KEYTRUDA"],
                            "generic_name": ["PEMBROLIZUMAB"],
                            "unii": ["DPT0O3T46P"],
                            "pharm_class_epc": [
                                "Programmed Death Receptor-1-blocking Antibody [EPC]"
                            ],
                        },
                        "submissions": [
                            {
                                "submission_type": "SUPPL",
                                "submission_number": "150",
                                "submission_status": "AP",
                                "submission_status_date": "20261015",
                                "submission_class_code": "EFFICACY",
                                "submission_class_code_description": "Efficacy",
                                "review_priority": "PRIORITY",
                                "application_docs": [
                                    {"url": "https://www.accessdata.fda.gov/docs/125514s150.pdf"}
                                ],
                            },
                            {
                                "submission_type": "SUPPL",
                                "submission_number": "149",
                                "submission_status": "AP",
                                "submission_status_date": "20261001",
                                "submission_class_code": "MANUF (CMC)",
                            },
                        ],
                    },
                    {
                        "application_number": "NDA999999",
                        "sponsor_name": "OTHER PHARMA",
                        "openfda": {
                            "brand_name": ["SLEEPWELL"],
                            "generic_name": ["SOMEDRUG"],
                            "pharm_class_epc": ["Sedative [EPC]"],
                        },
                        "submissions": [
                            {
                                "submission_type": "ORIG",
                                "submission_number": "1",
                                "submission_status": "AP",
                                "submission_status_date": "20261020",
                                "submission_class_code": "TYPE 1",
                            }
                        ],
                    },
                ],
            },
        )

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
async def seeded_openfda(session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))
        session.add(
            Drug(
                canonical_name="Pembrolizumab",
                modality=DrugModality.MONOCLONAL_ANTIBODY,
                highest_phase="PHASE3",
            )
        )
        await session.commit()


@pytest.mark.usefixtures("seeded_openfda")
async def test_openfda_filters_oncology_links_drug_and_is_idempotent(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    fake = FakeOpenFda()
    async with fake.client() as client:
        first = await run_openfda_sync(
            session_factory,
            client,
            date_from=date(2026, 9, 1),
            date_to=date(2026, 12, 2),
            backoff_base=0,
        )
        assert first.status is SyncStatus.SUCCESS
        assert first.matched_oncology == 1
        assert first.inserted == 1
        assert first.events == 1

        # Re-run same window -> 0 new approvals, 0 duplicate events
        second = await run_openfda_sync(
            session_factory,
            client,
            date_from=date(2026, 9, 1),
            date_to=date(2026, 12, 2),
            backoff_base=0,
        )
        assert second.inserted == 0
        assert second.events == 0

    async with session_factory() as session:
        drug = (await session.execute(select(Drug))).scalar_one()
        assert drug.fda_unii == "DPT0O3T46P"
        assert drug.highest_phase == "APPROVED"

        approval = (await session.execute(select(RegulatoryApproval))).scalar_one()
        assert approval.drug_id == drug.id
        assert approval.application_number == "BLA125514"
        assert approval.submission_number == "150"

        event = (await session.execute(select(RdEvent))).scalar_one()
        assert event.evidence_tier == "L1"
        assert event.severity == "P0"
        assert event.drug_id == drug.id
