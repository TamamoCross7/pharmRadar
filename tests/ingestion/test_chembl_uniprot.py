from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import DrugModality, ReviewStatus
from src.drugs.models import Drug, DrugTarget, Target
from src.ingestion.chembl_uniprot import run_chembl_uniprot_enrichment
from src.ingestion.constants import SyncStatus
from src.ingestion.seeder import seed_sources_from_excel


class FakeChemblUniprot:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append(url)
        if "chembl/api/data/molecule.json" in url:
            pref = request.url.params.get("pref_name__iexact")
            syn = request.url.params.get("molecule_synonyms__molecule_synonym__iexact")
            if pref == "Osimertinib":
                return httpx.Response(
                    200,
                    json={
                        "molecules": [
                            {
                                "molecule_chembl_id": "CHEMBL3353410",
                                "pref_name": "OSIMERTINIB",
                                "molecule_type": "Small molecule",
                                "max_phase": "4.0",
                                "molecule_synonyms": [{"molecule_synonym": "Tagrisso"}],
                            }
                        ]
                    },
                )
            if syn == "DS-8201":
                return httpx.Response(
                    200,
                    json={
                        "molecules": [
                            {
                                "molecule_chembl_id": "CHEMBL4297524",
                                "pref_name": "TRASTUZUMAB DERUXTECAN",
                                "molecule_type": "Antibody",
                                "max_phase": "4.0",
                                "molecule_synonyms": [],
                            }
                        ]
                    },
                )
            return httpx.Response(200, json={"molecules": []})

        if "chembl/api/data/mechanism.json" in url:
            cid = request.url.params.get("molecule_chembl_id")
            if cid == "CHEMBL3353410":
                return httpx.Response(
                    200,
                    json={
                        "mechanisms": [
                            {
                                "target_chembl_id": "CHEMBL203",
                                "action_type": "INHIBITOR",
                                "mechanism_of_action": "Epidermal growth factor receptor inhibitor",
                            }
                        ]
                    },
                )
            return httpx.Response(200, json={"mechanisms": []})

        if "chembl/api/data/target/CHEMBL203.json" in url:
            return httpx.Response(
                200,
                json={
                    "pref_name": "Epidermal growth factor receptor",
                    "target_components": [{"accession": "P00533"}],
                },
            )

        if "rest.uniprot.org/uniprotkb/P00533.json" in url:
            return httpx.Response(
                200,
                json={
                    "primaryAccession": "P00533",
                    "genes": [{"geneName": {"value": "EGFR"}}],
                    "proteinDescription": {
                        "recommendedName": {
                            "fullName": {"value": "Epidermal growth factor receptor"}
                        }
                    },
                },
            )

        return httpx.Response(404)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
async def seeded_drugs(session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))
        session.add_all(
            [
                Drug(canonical_name="Osimertinib", modality=DrugModality.SMALL_MOLECULE),
                Drug(canonical_name="DS-8201", modality=DrugModality.OTHER),
                Drug(canonical_name="UNKNOWN-XYZ-99", modality=DrugModality.OTHER),
            ]
        )
        await session.commit()


@pytest.mark.usefixtures("seeded_drugs")
async def test_chembl_uniprot_enrichment_caches_and_marks_pending(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    fake = FakeChemblUniprot()
    async with fake.client() as client:
        first = await run_chembl_uniprot_enrichment(
            session_factory, client, limit=10, backoff_base=0
        )
        assert first.status is SyncStatus.SUCCESS
        assert first.checked == 3
        assert first.found == 2
        assert first.not_found == 1
        assert first.targets_linked == 1

        # Second run without force skips all checked drugs (0 HTTP calls)
        fake.calls.clear()
        second = await run_chembl_uniprot_enrichment(
            session_factory, client, limit=10, backoff_base=0
        )
        assert second.checked == 0
        assert fake.calls == []

    async with session_factory() as session:
        drugs = {d.canonical_name: d for d in (await session.execute(select(Drug))).scalars()}
        assert drugs["Osimertinib"].chembl_id == "CHEMBL3353410"
        assert drugs["Osimertinib"].highest_phase == "APPROVED"
        assert drugs["DS-8201"].chembl_id == "CHEMBL4297524"
        assert drugs["DS-8201"].modality == DrugModality.ADC
        assert drugs["UNKNOWN-XYZ-99"].review_status == ReviewStatus.PENDING
        assert drugs["UNKNOWN-XYZ-99"].extra_meta["chembl_status"] == "NOT_FOUND"

        target = (await session.execute(select(Target))).scalar_one()
        assert target.hgnc_symbol == "EGFR"
        assert target.uniprot_accession == "P00533"
        link = (await session.execute(select(DrugTarget))).scalar_one()
        assert link.action_type == "INHIBITOR"
