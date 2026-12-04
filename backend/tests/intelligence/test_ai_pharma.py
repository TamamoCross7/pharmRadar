from datetime import date

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs.constants import DrugModality, EntityType, ReviewStatus
from src.drugs.models import Drug, DrugOrganization, Organization
from src.ingestion.importer import import_manual_article
from src.intelligence.ai_pharma import classify_ai_pharma_signal
from src.intelligence.constants import DocType, EventSeverity, EventType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent


def test_classify_ai_pharma_signal_variants() -> None:
    is_ai, tags, event_type = classify_ai_pharma_signal(
        "AI-designed oncology inhibitor collaboration with Eli Lilly",
        "Upfront payment and milestone payments for generative protein discovery.",
    )
    assert is_ai is True
    assert "ai_pharma" in tags
    assert "ai_bd_deal" in tags
    assert "ai_drug_design" in tags
    assert event_type == EventType.BD_DEAL

    is_ai_non, tags_non, event_non = classify_ai_pharma_signal(
        "Phase 3 trial update for chemotherapy regimen",
        "Standard cytotoxic chemotherapy results in lung cancer.",
    )
    assert is_ai_non is False
    assert tags_non == []
    assert event_non is None

    is_ai_org, org_tags, _ = classify_ai_pharma_signal(
        "Q3 oncology pipeline update",
        "Phase 1 study enrollment completed.",
        is_ai_org=True,
    )
    assert is_ai_org is True
    assert org_tags == ["ai_pharma"]


async def test_import_manual_article_tags_ai_bd_deal(db_session: AsyncSession) -> None:
    org = Organization(name="Insilico Medicine", org_type="AI_BIOTECH", country="HK")
    db_session.add(org)
    await db_session.flush()

    res = await import_manual_article(
        db_session,
        title="Insilico signs strategic partnership for AI-discovered oncology target",
        source_name="Insilico Newswire",
        content="Includes upfront payment and milestone payments for solid tumor candidate.",
        evidence_tier=EvidenceTier.L3,
        organization_id=org.id,
    )
    assert res.created is True
    assert res.event_created is True

    ev = (await db_session.execute(select(RdEvent))).scalar_one()
    assert ev.event_type == EventType.BD_DEAL
    assert ev.severity == EventSeverity.P1
    assert ev.is_ai_pharma is True
    assert "ai_bd_deal" in ev.ai_tags


async def test_ai_pharma_filters_and_exports_api(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    ai_org = Organization(name="Recursion Pharmaceuticals", org_type="AI_BIOTECH", country="US")
    pharma_org = Organization(name="Traditional Pharma", org_type="PHARMA", country="US")
    db_session.add_all([ai_org, pharma_org])
    await db_session.flush()

    ai_drug_meta = Drug(
        canonical_name="ISM-AI-001",
        modality=DrugModality.SMALL_MOLECULE,
        highest_phase="PHASE2",
        review_status=ReviewStatus.VERIFIED,
        extra_meta={"is_ai_pharma": True, "ai_tags": ["ai_pharma", "ai_drug_design"]},
    )
    ai_drug_org = Drug(
        canonical_name="REC-994",
        modality=DrugModality.SMALL_MOLECULE,
        highest_phase="PHASE2",
        review_status=ReviewStatus.VERIFIED,
    )
    regular_drug = Drug(
        canonical_name="CHEM-STD-100",
        modality=DrugModality.ADC,
        highest_phase="PHASE3",
        review_status=ReviewStatus.VERIFIED,
    )
    db_session.add_all([ai_drug_meta, ai_drug_org, regular_drug])
    await db_session.flush()

    db_session.add(
        DrugOrganization(
            drug_id=ai_drug_org.id,
            organization_id=ai_org.id,
            role="ORIGINATOR",
        )
    )
    db_session.add(
        DrugOrganization(
            drug_id=regular_drug.id,
            organization_id=pharma_org.id,
            role="ORIGINATOR",
        )
    )

    ai_doc = EvidenceDoc(
        doc_type=DocType.SEC_FILING,
        source_name="SEC EDGAR (8-K)",
        external_id="0001601830-26-000001",
        title="[8-K] Recursion Pharmaceuticals: Collaboration Update",
        evidence_tier=EvidenceTier.L3,
    )
    db_session.add(ai_doc)
    await db_session.flush()

    db_session.add(
        DocEntityLink(
            doc_type=DocType.SEC_FILING,
            doc_id=ai_doc.id,
            entity_type=EntityType.ORGANIZATION,
            entity_id=ai_org.id,
            relation_role="FILER",
        )
    )

    ev_meta = RdEvent(
        event_type=EventType.BD_DEAL,
        severity=EventSeverity.P1,
        title="AI BD Deal Event",
        event_date=date(2026, 11, 10),
        drug_id=ai_drug_meta.id,
        evidence_tier=EvidenceTier.L3,
        fingerprint="ai-ev-1",
        extra_meta={"is_ai_pharma": True, "ai_tags": ["ai_pharma", "ai_bd_deal"]},
    )
    ev_doc_linked = RdEvent(
        event_type=EventType.DISCOVERY,
        severity=EventSeverity.P2,
        title="Recursion SEC Filing",
        event_date=date(2026, 11, 9),
        evidence_doc_id=ai_doc.id,
        evidence_tier=EvidenceTier.L3,
        fingerprint="ai-ev-2",
    )
    ev_regular = RdEvent(
        event_type=EventType.APPROVAL,
        severity=EventSeverity.P0,
        title="Regular Approval Event",
        event_date=date(2026, 11, 8),
        drug_id=regular_drug.id,
        evidence_tier=EvidenceTier.L1,
        fingerprint="reg-ev-1",
    )
    db_session.add_all([ev_meta, ev_doc_linked, ev_regular])
    await db_session.commit()

    # Drugs filter
    drugs_resp = await client.get("/api/v1/drugs?ai_pharma_only=true")
    assert drugs_resp.status_code == 200
    drugs_data = drugs_resp.json()
    assert drugs_data["total"] == 2
    names = {item["canonical_name"] for item in drugs_data["items"]}
    assert names == {"ISM-AI-001", "REC-994"}
    assert all(item["is_ai_pharma"] is True for item in drugs_data["items"])

    # Drug detail reflects AI_BIOTECH org
    detail_resp = await client.get(f"/api/v1/drugs/{ai_drug_org.id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["is_ai_pharma"] is True
    assert "ai_pharma" in detail_resp.json()["ai_tags"]

    # Events filter
    events_resp = await client.get("/api/v1/intelligence/events?ai_pharma_only=true")
    assert events_resp.status_code == 200
    events_data = events_resp.json()
    assert events_data["total"] == 2
    titles = {item["title"] for item in events_data["items"]}
    assert titles == {"AI BD Deal Event", "Recursion SEC Filing"}
    assert all(item["is_ai_pharma"] is True for item in events_data["items"])

    # Exports
    drugs_export = await client.get("/api/v1/exports/drugs?format=csv&ai_pharma_only=true")
    assert drugs_export.status_code == 200
    assert "ISM-AI-001" in drugs_export.text
    assert "CHEM-STD-100" not in drugs_export.text

    events_export = await client.get(
        "/api/v1/exports/events?format=csv&ai_pharma_only=true"
    )
    assert events_export.status_code == 200
    assert "AI BD Deal Event" in events_export.text
    assert "Regular Approval Event" not in events_export.text
