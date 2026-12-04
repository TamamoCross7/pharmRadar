from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs.constants import DrugModality
from src.drugs.models import Drug
from src.trials.models import ClinicalTrial


async def test_fts5_triggers_and_drug_search_endpoint(
    db_session: AsyncSession,
    client: AsyncClient,
) -> None:
    drug = Drug(
        canonical_name="Trastuzumab deruxtecan",
        inn_name="trastuzumab deruxtecan",
        modality=DrugModality.ADC,
        highest_phase="APPROVED",
        chembl_id="CHEMBL4297524",
        description="HER2-directed antibody-drug conjugate for breast and gastric cancer.",
    )
    trial = ClinicalTrial(
        nct_id="NCT05000001",
        brief_title="Phase 3 Study of Trastuzumab Deruxtecan in HER2-Low Breast Cancer",
        phase="PHASE3",
        overall_status="RECRUITING",
        lead_sponsor_name="Daiichi Sankyo",
    )
    db_session.add_all([drug, trial])
    await db_session.commit()

    trial_rowids = list(
        (
            await db_session.execute(
                text(
                    "SELECT rowid FROM clinical_trial_fts "
                    "WHERE clinical_trial_fts MATCH '\"Deruxtecan\"*'"
                )
            )
        ).scalars()
    )
    assert trial_rowids == [trial.id]

    list_resp = await client.get("/api/v1/drugs", params={"q": "deruxtecan"})
    assert list_resp.status_code == 200
    payload = list_resp.json()
    assert payload["total"] == 1
    assert payload["items"][0]["canonical_name"] == "Trastuzumab deruxtecan"

    detail_resp = await client.get(f"/api/v1/drugs/{drug.id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["chembl_id"] == "CHEMBL4297524"

    missing_resp = await client.get("/api/v1/drugs/999999")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error_code"] == "DRUG_NOT_FOUND"
