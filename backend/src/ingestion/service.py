from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.ingestion.constants import SyncStatus
from src.ingestion.models import DataSource, SyncRun
from src.models import utc_now

DEFAULT_LOOKBACK_DAYS = 90
WATERMARK_OVERLAP_DAYS = 2


async def list_data_sources(
    session: AsyncSession,
    *,
    tier: str | None = None,
    collection_level: str | None = None,
    is_enabled: bool | None = None,
) -> tuple[int, list[DataSource]]:
    """Query registered data sources with optional tier/level/enabled filters."""
    stmt = select(DataSource)
    if tier is not None:
        stmt = stmt.where(DataSource.tier == tier)
    if collection_level is not None:
        stmt = stmt.where(DataSource.collection_level == collection_level)
    if is_enabled is not None:
        stmt = stmt.where(DataSource.is_enabled.is_(is_enabled))

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int((await session.execute(count_stmt)).scalar_one())
    items = list((await session.execute(stmt.order_by(DataSource.tier, DataSource.id))).scalars())
    return total, items


async def get_source_by_code(session: AsyncSession, code: str) -> DataSource | None:
    """Fetch a registered data source by its unique code."""
    result = await session.execute(select(DataSource).where(DataSource.code == code))
    return result.scalar_one_or_none()


async def start_sync_run(
    session: AsyncSession,
    source: DataSource,
    cursor_state: dict[str, Any],
) -> SyncRun:
    """Create a RUNNING sync_run row carrying the initial cursor checkpoint."""
    run = SyncRun(
        data_source_id=source.id,
        status=SyncStatus.RUNNING,
        cursor_state=cursor_state,
    )
    session.add(run)
    await session.flush()
    return run


async def find_resumable_run(session: AsyncSession, source: DataSource) -> SyncRun | None:
    """Return the latest unfinished run that still has a page token to continue from."""
    stmt = (
        select(SyncRun)
        .where(
            SyncRun.data_source_id == source.id,
            SyncRun.status.in_([SyncStatus.RUNNING, SyncStatus.FAILED, SyncStatus.PARTIAL]),
        )
        .order_by(SyncRun.id.desc())
    )
    for run in (await session.execute(stmt)).scalars():
        if run.cursor_state and run.cursor_state.get("next_page_token"):
            return run
    return None


def resolve_sync_window(
    *,
    today: date,
    last_synced_at: datetime | None,
    days: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> tuple[date, date | None]:
    """Pick the LastUpdatePostDate window for a sync.

    Priority: explicit --from > --days > watermark (minus a safety overlap) > 90 days.
    ``date_to=None`` means open-ended ("up to now"), the only case that moves the watermark.
    """
    if date_from is not None:
        return date_from, date_to
    if days is not None:
        return today - timedelta(days=days), date_to
    if last_synced_at is not None:
        return last_synced_at.date() - timedelta(days=WATERMARK_OVERLAP_DAYS), date_to
    return today - timedelta(days=DEFAULT_LOOKBACK_DAYS), date_to


async def finish_sync_run(
    session: AsyncSession,
    run: SyncRun,
    *,
    status: SyncStatus,
    error_message: str | None = None,
) -> None:
    """Close a sync_run with its final status."""
    run.status = status
    run.finished_at = utc_now()
    run.error_message = error_message
    await session.flush()
