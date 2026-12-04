from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.ingestion import service as ingestion_service
from src.ingestion.clinicaltrials import (
    SOURCE_CODE,
    parse_ct_date,
    parse_study,
    run_clinical_trials_sync,
)
from src.ingestion.constants import SyncStatus
from src.ingestion.models import SyncRun
from src.ingestion.seeder import seed_sources_from_excel
from src.intelligence.models import RdEvent
from src.trials.models import ClinicalTrial, TrialChangelog


def make_study(
    nct_id: str,
    *,
    status: str = "RECRUITING",
    phases: list[str] | None = None,
    has_results: bool = False,
    enrollment: int = 100,
    updated: str = "2026-11-30",
) -> dict[str, Any]:
    return {
        "protocolSection": {
            "identificationModule": {"nctId": nct_id, "briefTitle": f"Study {nct_id}"},
            "statusModule": {
                "overallStatus": status,
                "startDateStruct": {"date": "2026-12"},
                "primaryCompletionDateStruct": {"date": "2030-12-31"},
                "lastUpdatePostDateStruct": {"date": updated},
            },
            "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Acme Bio"}},
            "conditionsModule": {"conditions": ["Lung Cancer"]},
            "designModule": {
                "studyType": "INTERVENTIONAL",
                "phases": phases if phases is not None else ["PHASE2"],
                "enrollmentInfo": {"count": enrollment},
            },
            "armsInterventionsModule": {
                "interventions": [{"type": "DRUG", "name": "DrugX", "otherNames": ["AB-123"]}]
            },
            "outcomesModule": {"primaryOutcomes": [{"measure": "ORR"}]},
            "contactsLocationsModule": {"locations": [{"country": "China"}]},
        },
        "hasResults": has_results,
    }


class FakeRegistry:
    """MockTransport handler serving paged studies, with an optional injected outage."""

    def __init__(self, pages: list[list[dict[str, Any]]]) -> None:
        self.pages = pages
        self.fail_on_token: str | None = None
        self.seen_tokens: list[str | None] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        token = request.url.params.get("pageToken")
        self.seen_tokens.append(token)
        if token is not None and token == self.fail_on_token:
            raise httpx.ConnectError("simulated outage", request=request)
        index = 0 if token is None else int(token.removeprefix("tok"))
        body: dict[str, Any] = {"studies": self.pages[index]}
        if index + 1 < len(self.pages):
            body["nextPageToken"] = f"tok{index + 1}"
        return httpx.Response(200, json=body)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
async def seeded(session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))


async def _count(factory: async_sessionmaker[AsyncSession], model: type) -> int:
    async with factory() as session:
        return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


def test_parse_ct_date_accepts_month_only() -> None:
    assert parse_ct_date("2026-12") == date(2026, 12, 1)
    assert parse_ct_date("2026-12-31") == date(2026, 12, 31)
    assert parse_ct_date(None) is None
    assert parse_ct_date("garbage") is None


def test_parse_study_maps_fields_and_drops_na_phase() -> None:
    record = parse_study(make_study("NCT01", phases=["PHASE1", "PHASE2"]))
    assert record is not None
    assert record.phase == "PHASE1/PHASE2"
    assert record.start_date == date(2026, 12, 1)
    assert record.countries == ["China"]
    assert record.interventions[0]["other_names"] == ["AB-123"]

    na_record = parse_study(make_study("NCT02", phases=["NA"]))
    assert na_record is not None and na_record.phase is None
    assert parse_study({"protocolSection": {}}) is None


def test_resolve_sync_window_priority() -> None:
    today = date(2026, 12, 2)
    resolve = ingestion_service.resolve_sync_window
    assert resolve(today=today, last_synced_at=None) == (date(2026, 9, 3), None)
    assert resolve(today=today, last_synced_at=None, days=7) == (date(2026, 11, 25), None)
    mark = datetime(2026, 11, 30, 8, 0)
    assert resolve(today=today, last_synced_at=mark) == (date(2026, 11, 28), None)
    assert resolve(today=today, last_synced_at=mark, days=7) == (date(2026, 11, 25), None)
    explicit = resolve(
        today=today, last_synced_at=mark, date_from=date(2025, 1, 1), date_to=date(2025, 6, 30)
    )
    assert explicit == (date(2025, 1, 1), date(2025, 6, 30))


async def test_sync_requires_registered_source(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    registry = FakeRegistry([[]])
    async with registry.client() as client:
        with pytest.raises(RuntimeError, match="seed-sources"):
            await run_clinical_trials_sync(session_factory, client, backoff_base=0)


@pytest.mark.usefixtures("seeded")
async def test_rerun_is_idempotent_across_pages(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    registry = FakeRegistry([[make_study("NCT01"), make_study("NCT02")], [make_study("NCT03")]])
    async with registry.client() as client:
        first = await run_clinical_trials_sync(session_factory, client, days=90, backoff_base=0)
        second = await run_clinical_trials_sync(session_factory, client, days=90, backoff_base=0)

    assert first.status is SyncStatus.SUCCESS
    assert (first.pages, first.fetched, first.inserted, first.events) == (2, 3, 3, 0)
    assert (second.inserted, second.updated, second.unchanged) == (0, 0, 3)
    assert await _count(session_factory, ClinicalTrial) == 3
    assert await _count(session_factory, TrialChangelog) == 0


@pytest.mark.usefixtures("seeded")
async def test_changes_are_audited_and_events_are_not_duplicated(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    registry = FakeRegistry([[make_study("NCT01", phases=["PHASE2"])]])
    async with registry.client() as client:
        await run_clinical_trials_sync(session_factory, client, days=90, backoff_base=0)

        registry.pages = [
            [make_study("NCT01", status="TERMINATED", phases=["PHASE3"], updated="2026-12-01")]
        ]
        changed = await run_clinical_trials_sync(session_factory, client, days=90, backoff_base=0)
        assert (changed.updated, changed.events) == (1, 2)

        again = await run_clinical_trials_sync(session_factory, client, days=90, backoff_base=0)
        assert (again.updated, again.unchanged, again.events) == (0, 1, 0)

        # Same terminal state but another field drifts: audited, yet no duplicate event.
        registry.pages = [
            [
                make_study(
                    "NCT01",
                    status="TERMINATED",
                    phases=["PHASE3"],
                    enrollment=250,
                    updated="2026-12-02",
                )
            ]
        ]
        drift = await run_clinical_trials_sync(session_factory, client, days=90, backoff_base=0)
        assert (drift.updated, drift.events) == (1, 0)

    async with session_factory() as session:
        fields = set((await session.execute(select(TrialChangelog.field_name))).scalars())
        events = list((await session.execute(select(RdEvent))).scalars())

    assert fields == {"overall_status", "phase", "enrollment_count"}
    assert {event.event_type for event in events} == {"TRIAL_TERMINATED", "PHASE_ADVANCE"}
    assert all(event.severity == "P1" and event.evidence_tier == "L2" for event in events)
    assert len({event.fingerprint for event in events}) == 2


@pytest.mark.usefixtures("seeded")
async def test_results_posted_emits_readout_event(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    registry = FakeRegistry([[make_study("NCT01")]])
    async with registry.client() as client:
        await run_clinical_trials_sync(session_factory, client, days=90, backoff_base=0)
        registry.pages = [[make_study("NCT01", has_results=True)]]
        summary = await run_clinical_trials_sync(session_factory, client, days=90, backoff_base=0)

    assert summary.events == 1
    async with session_factory() as session:
        event = (await session.execute(select(RdEvent))).scalar_one()
    assert event.event_type == "RESULT_READOUT"


@pytest.mark.usefixtures("seeded")
async def test_resume_continues_from_failed_page(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    registry = FakeRegistry([[make_study("NCT01")], [make_study("NCT02")], [make_study("NCT03")]])
    registry.fail_on_token = "tok1"
    async with registry.client() as client:
        failed = await run_clinical_trials_sync(session_factory, client, days=90, backoff_base=0)

        assert failed.status is SyncStatus.FAILED
        assert failed.fetched == 1 and "ConnectError" in (failed.error or "")
        async with session_factory() as session:
            run = await session.get(SyncRun, failed.run_id)
            assert run.cursor_state["next_page_token"] == "tok1"
        assert await _count(session_factory, ClinicalTrial) == 1

        registry.fail_on_token = None
        registry.seen_tokens.clear()
        resumed = await run_clinical_trials_sync(
            session_factory, client, resume=True, backoff_base=0
        )

    assert registry.seen_tokens[0] == "tok1"  # page 1 was NOT fetched again
    assert resumed.run_id == failed.run_id
    assert resumed.status is SyncStatus.SUCCESS
    assert (resumed.pages, resumed.fetched, resumed.inserted) == (3, 3, 3)
    assert await _count(session_factory, ClinicalTrial) == 3


@pytest.mark.usefixtures("seeded")
async def test_watermark_moves_only_for_open_ended_windows(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    registry = FakeRegistry([[make_study("NCT01")]])
    async with registry.client() as client:
        await run_clinical_trials_sync(
            session_factory,
            client,
            date_from=date(2025, 1, 1),
            date_to=date(2025, 6, 30),
            backoff_base=0,
        )
        async with session_factory() as session:
            source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
            assert source.last_synced_at is None

        await run_clinical_trials_sync(session_factory, client, days=7, backoff_base=0)
        async with session_factory() as session:
            source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
            assert source.last_synced_at is not None
