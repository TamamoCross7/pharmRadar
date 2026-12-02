from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs.constants import DrugModality
from src.drugs.models import Drug, EntityAlias, Organization
from src.drugs.normalizer import extract_entities_from_trials
from src.trials.models import ClinicalTrial, TrialDrug


async def test_extract_entities_excludes_placebo_splits_aliases_and_is_idempotent(
    db_session: AsyncSession,
) -> None:
    t1 = ClinicalTrial(
        nct_id="NCT10000001",
        brief_title="T-DXd in Gastric Cancer",
        phase="PHASE2",
        overall_status="RECRUITING",
        lead_sponsor_name="Daiichi Sankyo",
        interventions_json=[
            {
                "type": "DRUG",
                "name": "Trastuzumab Deruxtecan (T-DXd)",
                "other_names": ["DS-8201", "Enhertu"],
            },
            {"type": "DRUG", "name": "Placebo (normal saline)", "other_names": []},
            {"type": "PROCEDURE", "name": "Tumor Biopsy", "other_names": []},
        ],
    )
    t2 = ClinicalTrial(
        nct_id="NCT10000002",
        brief_title="DS-8201 Phase 3",
        phase="PHASE3",
        overall_status="RECRUITING",
        lead_sponsor_name="Daiichi Sankyo",
        interventions_json=[
            {"type": "BIOLOGICAL", "name": "DS-8201", "other_names": []},
            {"type": "DRUG", "name": "Osimertinib", "other_names": ["AZD9291"]},
        ],
    )
    db_session.add_all([t1, t2])
    await db_session.commit()

    stats1 = await extract_entities_from_trials(db_session)
    assert stats1.trials_processed == 2
    assert stats1.orgs_created == 1
    assert stats1.drugs_created == 2
    assert stats1.links_created == 3

    drugs = {d.canonical_name: d for d in (await db_session.execute(select(Drug))).scalars().all()}
    assert set(drugs.keys()) == {"Trastuzumab Deruxtecan", "Osimertinib"}
    assert drugs["Trastuzumab Deruxtecan"].modality == DrugModality.ADC
    assert drugs["Trastuzumab Deruxtecan"].highest_phase == "PHASE3"
    assert drugs["Osimertinib"].modality == DrugModality.SMALL_MOLECULE

    aliases = set((await db_session.execute(select(EntityAlias.alias))).scalars().all())
    expected = {"Trastuzumab Deruxtecan", "T-DXd", "DS-8201", "Enhertu", "Osimertinib", "AZD9291"}
    assert expected <= aliases

    # Second run is completely idempotent
    stats2 = await extract_entities_from_trials(db_session)
    assert stats2.drugs_created == 0
    assert stats2.orgs_created == 0
    assert stats2.aliases_created == 0
    assert stats2.links_created == 0
    assert int((await db_session.execute(select(func.count(Organization.id)))).scalar_one()) == 1
    assert int((await db_session.execute(select(func.count(TrialDrug.id)))).scalar_one()) == 3
