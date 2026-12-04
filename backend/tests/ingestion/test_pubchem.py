from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs.constants import DrugModality, EntityType
from src.drugs.models import Drug, EntityAlias
from src.ingestion.constants import SyncStatus
from src.ingestion.pubchem import run_pubchem_enrichment
from src.ingestion.seeder import seed_sources_from_excel


class FakePubChemApi:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append(url)
        if "/compound/name/Osimertinib/property/" in url:
            smiles = "CN(C)CCN(C)C1=CC(=C(C=C1NC(=O)C=C)NC2=NC=CC(=N2)C3=CN(C4=CC=CC=C43)C)OC"
            return httpx.Response(
                200,
                json={
                    "PropertyTable": {
                        "Properties": [
                            {
                                "CID": 71496458,
                                "CanonicalSMILES": smiles,
                                "IsomericSMILES": smiles,
                                "InChIKey": "DUYJMQONPNNFJV-UHFFFAOYSA-N",
                                "MolecularFormula": "C28H33N7O2",
                                "MolecularWeight": "499.6",
                            }
                        ]
                    }
                },
            )
        if "/compound/cid/71496458/synonyms/JSON" in url:
            return httpx.Response(
                200,
                json={
                    "InformationList": {
                        "Information": [
                            {"CID": 71496458, "Synonym": ["Osimertinib", "AZD9291", "Tagrisso"]}
                        ]
                    }
                },
            )
        return httpx.Response(404, json={"Fault": {"Code": "PUGREST.NotFound"}})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
async def seeded_pubchem_drugs(session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))
        session.add_all(
            [
                Drug(canonical_name="Osimertinib", modality=DrugModality.SMALL_MOLECULE),
                Drug(
                    canonical_name="Pembrolizumab",
                    modality=DrugModality.MONOCLONAL_ANTIBODY,
                ),
                Drug(canonical_name="UNKNOWN-SM-01", modality=DrugModality.SMALL_MOLECULE),
            ]
        )
        await session.commit()


@pytest.mark.usefixtures("seeded_pubchem_drugs")
async def test_pubchem_enrichment_persists_properties_and_skips_ineligible(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    fake = FakePubChemApi()
    async with fake.client() as client:
        first = await run_pubchem_enrichment(
            session_factory,
            client,
            limit=10,
            delay_seconds=0.0,
            backoff_base=0.0,
        )
        assert first.status is SyncStatus.SUCCESS
        assert first.checked == 2
        assert first.found == 1
        assert first.not_found == 1
        assert first.aliases_added == 3

        # Re-run without force skips already checked drugs
        fake.calls.clear()
        second = await run_pubchem_enrichment(
            session_factory,
            client,
            limit=10,
            delay_seconds=0.0,
            backoff_base=0.0,
        )
        assert second.status is SyncStatus.SUCCESS
        assert second.checked == 0
        assert fake.calls == []

    async with session_factory() as session:
        drugs = {d.canonical_name: d for d in (await session.execute(select(Drug))).scalars()}
        osi = drugs["Osimertinib"]
        assert osi.pubchem_cid == "71496458"
        assert osi.extra_meta["pubchem_checked"] is True
        assert osi.extra_meta["pubchem"]["molecular_formula"] == "C28H33N7O2"
        assert osi.extra_meta["pubchem"]["inchikey"] == "DUYJMQONPNNFJV-UHFFFAOYSA-N"

        unknown = drugs["UNKNOWN-SM-01"]
        assert unknown.pubchem_cid is None
        assert unknown.extra_meta["pubchem_checked"] is True

        mabs = drugs["Pembrolizumab"]
        assert mabs.pubchem_cid is None
        assert mabs.extra_meta is None

        aliases = {
            a.alias
            for a in (
                await session.execute(
                    select(EntityAlias).where(
                        EntityAlias.entity_type == EntityType.DRUG,
                        EntityAlias.entity_id == osi.id,
                    )
                )
            ).scalars()
        }
        assert {"AZD9291", "Tagrisso"}.issubset(aliases)
