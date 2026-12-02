import json
from datetime import date
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.exceptions import BadRequestException
from src.intelligence.config import IntelligenceSettings
from src.intelligence.constants import EventSeverity, EventType, EvidenceTier
from src.intelligence.extractor import run_llm_event_enrichment
from src.intelligence.models import RdEvent
from src.intelligence.reporter import generate_weekly_report, save_weekly_report
from src.trials.models import ClinicalResult, ClinicalTrial


class FakeOpenAiEndpoint:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        self.calls.append(body)
        assert body["model"] == "deepseek-chat"
        assert request.headers["authorization"] == "Bearer test-secret-key"
        reply = {
            "zh_title": "奥希替尼三期试验公布 OS 显著获益",
            "zh_summary": "三期试验达到主要终点，中位 OS 达 38.6 个月，HR=0.80。",
            "severity": "P0",
            "endpoints": [
                {
                    "endpoint_type": "OS",
                    "endpoint_title": "Median Overall Survival",
                    "metric_value": "38.6",
                    "unit": "months",
                    "hazard_ratio": "0.80",
                    "p_value": "0.046",
                    "arm_group": "Osimertinib",
                    "population_desc": "EGFR-mutated NSCLC",
                }
            ],
        }
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}]},
        )

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


async def test_llm_enrichment_requires_key_extracts_endpoints_and_skips_cached(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        trial = ClinicalTrial(
            nct_id="NCT02296125",
            brief_title="FLAURA Osimertinib Trial",
            phase="PHASE3",
            overall_status="COMPLETED",
        )
        session.add(trial)
        await session.flush()
        ev = RdEvent(
            event_type=EventType.RESULT_READOUT,
            severity=EventSeverity.P1,
            title="NCT02296125 results posted",
            event_date=date(2026, 12, 1),
            clinical_trial_id=trial.id,
            evidence_tier=EvidenceTier.L2,
            source_url="https://clinicaltrials.gov/study/NCT02296125",
            fingerprint="llm-test-fp-1",
        )
        session.add(ev)
        await session.commit()

    empty_cfg = IntelligenceSettings(
        openai_baseurl="https://api.example.com/v1",
        openai_apikey="",
        model="deepseek-chat",
    )
    fake = FakeOpenAiEndpoint()
    async with fake.client() as client:
        try:
            await run_llm_event_enrichment(session_factory, client, settings_override=empty_cfg)
            raise AssertionError("Expected BadRequestException when openai_apikey is empty")
        except BadRequestException as exc:
            assert exc.error_code == "LLM_NOT_CONFIGURED"

        valid_cfg = IntelligenceSettings(
            openai_baseurl="https://api.example.com/v1",
            openai_apikey="test-secret-key",
            model="deepseek-chat",
        )
        summary1 = await run_llm_event_enrichment(
            session_factory, client, limit=10, settings_override=valid_cfg
        )
        assert summary1.processed == 1
        assert summary1.endpoints_inserted == 1

        # Second run skips already processed event (0 LLM HTTP calls)
        fake.calls.clear()
        summary2 = await run_llm_event_enrichment(
            session_factory, client, limit=10, settings_override=valid_cfg
        )
        assert summary2.processed == 0
        assert summary2.skipped == 1
        assert fake.calls == []

    async with session_factory() as session:
        refreshed = (await session.execute(select(RdEvent))).scalar_one()
        assert refreshed.zh_title == "奥希替尼三期试验公布 OS 显著获益"
        assert refreshed.severity == EventSeverity.P0
        assert refreshed.extra_meta["llm_model"] == "deepseek-chat"

        res = (await session.execute(select(ClinicalResult))).scalar_one()
        assert res.endpoint_type == "OS"
        assert res.metric_value == "38.6"
        assert res.hazard_ratio == "0.80"


async def test_weekly_report_generation_and_download(
    db_session: AsyncSession,
    client: httpx.AsyncClient,
    tmp_path: Path,
) -> None:
    db_session.add_all(
        [
            RdEvent(
                event_type=EventType.APPROVAL,
                severity=EventSeverity.P0,
                title="FDA Approved Keytruda",
                zh_title="FDA 批准帕博利珠单抗新适应症",
                zh_summary="获得完全批准。",
                event_date=date(2026, 12, 1),
                evidence_tier=EvidenceTier.L1,
                source_url="https://www.fda.gov/test",
                fingerprint="rep-fp-1",
            ),
            RdEvent(
                event_type=EventType.TRIAL_TERMINATED,
                severity=EventSeverity.P1,
                title="Trial terminated",
                zh_title="NCT99999999 试验终止",
                event_date=date(2026, 12, 1),
                evidence_tier=EvidenceTier.L2,
                fingerprint="rep-fp-2",
            ),
        ]
    )
    await db_session.commit()

    md_text, counts = await generate_weekly_report(
        db_session, days=7, report_date=date(2026, 12, 2)
    )
    assert counts["approvals"] == 1
    assert counts["risks"] == 1
    assert "# 全球抗癌药研发情报周报（2026-12-02）" in md_text
    assert "FDA 批准帕博利珠单抗新适应症" in md_text

    saved = save_weekly_report(md_text, date(2026, 12, 2), output_dir=tmp_path)
    assert saved.exists()

    resp = await client.get("/reports/weekly.md", params={"days": 30})
    assert resp.status_code == 200
    assert "全球抗癌药研发情报周报" in resp.text
