from pathlib import Path

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.ingestion.seeder import seed_sources_from_excel


async def test_seed_sources_idempotent_and_api_filter(
    db_session: AsyncSession,
    client: AsyncClient,
) -> None:
    excel_path = Path("数据信息源汇总.xlsx")
    first_report = await seed_sources_from_excel(db_session, excel_path)
    assert first_report.inserted == 37
    assert first_report.updated == 0
    assert first_report.total == 37
    assert first_report.by_tier == {"P0": 9, "P1": 10, "T1": 12, "T2": 6}

    second_report = await seed_sources_from_excel(db_session, excel_path)
    assert second_report.inserted == 0
    assert second_report.updated == 0
    assert second_report.total == 37

    response = await client.get("/api/v1/sources", params={"tier": "P0", "is_enabled": "true"})
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 9
    codes = {item["code"] for item in data["items"]}
    assert "clinicaltrials_gov" in codes
    assert "openfda_drugsfda" in codes
    assert "ema_medicines" in codes
    assert "pubchem" in codes
    assert "sec_edgar" in codes
