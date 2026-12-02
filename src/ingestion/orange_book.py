import asyncio
import io
import json
import logging
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.approvals.models import RegulatoryApproval
from src.drugs import service as drug_service
from src.drugs.constants import EntityType
from src.drugs.models import Drug, EntityAlias
from src.ingestion import service as ingestion_service
from src.ingestion.constants import SyncStatus
from src.ingestion.models import DataSource, SyncRun

logger = logging.getLogger(__name__)

SOURCE_CODE = "fda_orange_book"
ORANGE_BOOK_BULK_URL = (
    "https://download.open.fda.gov/drug/orangebook/drug-orangebook-0001-of-0001.json.zip"
)

ProgressCallback = Callable[[str], None]


@dataclass(slots=True)
class OrangeBookSummary:
    """Outcome summary for an FDA Orange Book bulk patent sync."""

    status: SyncStatus
    run_id: int
    records_scanned: int = 0
    drugs_updated: int = 0
    error: str | None = None


def _normalize_app_num(raw: str | None) -> str:
    if not raw:
        return ""
    cleaned = raw.strip().upper()
    if cleaned.startswith("N") and not cleaned.startswith("NDA") and cleaned[1:].isdigit():
        return f"NDA{cleaned[1:]}"
    return cleaned


def _parse_orange_book_bytes(raw_bytes: bytes, *, is_zip: bool) -> list[dict[str, Any]]:
    if is_zip:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            json_names = [n for n in zf.namelist() if n.endswith(".json")]
            if not json_names:
                return []
            data = json.loads(zf.read(json_names[0]).decode("utf-8"))
    else:
        data = json.loads(raw_bytes.decode("utf-8"))
    if isinstance(data, dict):
        return list(data.get("results") or [])
    if isinstance(data, list):
        return data
    return []


async def run_orange_book_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    local_file: Path | None = None,
    progress: ProgressCallback | None = None,
) -> OrangeBookSummary:
    """Attach FDA Orange Book patent & exclusivity expiry metadata to matched drugs."""
    emit = progress or (lambda _msg: None)

    async with session_factory() as session:
        source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
        if source is None:
            raise RuntimeError(
                f"Data source '{SOURCE_CODE}' is not registered; run `seed-sources` first."
            )
        run = await ingestion_service.start_sync_run(
            session, source, {"local_file": str(local_file) if local_file else None}
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    try:
        if local_file is not None:
            raw_bytes = await asyncio.to_thread(local_file.read_bytes)
            is_zip = local_file.suffix.lower() == ".zip"
        else:
            emit("Downloading FDA Orange Book bulk JSON archive...")
            resp = await client.get(ORANGE_BOOK_BULK_URL, follow_redirects=True, timeout=120.0)
            resp.raise_for_status()
            raw_bytes = resp.content
            is_zip = True

        records = _parse_orange_book_bytes(raw_bytes, is_zip=is_zip)
    except Exception as exc:
        logger.exception("FDA Orange Book sync failed")
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(
                session, run, status=SyncStatus.FAILED, error_message=f"{type(exc).__name__}: {exc}"
            )
            await session.commit()
        return OrangeBookSummary(
            status=SyncStatus.FAILED,
            run_id=run_id,
            error=f"{type(exc).__name__}: {exc}",
        )

    drugs_updated = 0
    async with session_factory() as session:
        app_to_drug: dict[str, int] = {}
        for app_num, did in (
            await session.execute(
                select(RegulatoryApproval.application_number, RegulatoryApproval.drug_id).where(
                    RegulatoryApproval.drug_id.is_not(None)
                )
            )
        ).all():
            app_to_drug[_normalize_app_num(app_num)] = did

        alias_map: dict[str, int] = {}
        for row in (
            await session.execute(
                select(EntityAlias).where(EntityAlias.entity_type == EntityType.DRUG)
            )
        ).scalars():
            alias_map[row.normalized_key] = row.entity_id

        patents_by_drug: dict[int, list[dict[str, Any]]] = {}
        exclusivity_by_drug: dict[int, list[dict[str, Any]]] = {}

        for item in records:
            patents = item.get("patents") or []
            exclusivities = item.get("exclusivity") or []
            if not patents and not exclusivities:
                continue

            app_num = _normalize_app_num(item.get("application_number"))
            drug_id = app_to_drug.get(app_num)
            if drug_id is None:
                openfda = item.get("openfda") or {}
                for name in (openfda.get("generic_name") or []) + (openfda.get("brand_name") or []):
                    norm = drug_service.normalize_alias_key(str(name))
                    if norm in alias_map:
                        drug_id = alias_map[norm]
                        break
            if drug_id is None:
                continue

            if patents:
                patents_by_drug.setdefault(drug_id, []).extend(
                    {
                        "application_number": app_num,
                        "patent_number": p.get("patent_number"),
                        "patent_expire_date": p.get("patent_expire_date") or p.get("expire_date"),
                        "drug_substance_flag": p.get("drug_substance_flag"),
                        "drug_product_flag": p.get("drug_product_flag"),
                    }
                    for p in patents[:20]
                )
            if exclusivities:
                exclusivity_by_drug.setdefault(drug_id, []).extend(
                    {
                        "application_number": app_num,
                        "exclusivity_code": e.get("exclusivity_code"),
                        "exclusivity_date": e.get("exclusivity_date"),
                    }
                    for e in exclusivities[:10]
                )

        touched_ids = set(patents_by_drug) | set(exclusivity_by_drug)
        for did in touched_ids:
            drug = await session.get(Drug, did)
            if drug is None:
                continue
            meta = dict(drug.extra_meta or {})
            if did in patents_by_drug:
                meta["orange_book_patents"] = patents_by_drug[did][:30]
            if did in exclusivity_by_drug:
                meta["orange_book_exclusivity"] = exclusivity_by_drug[did][:15]
            drug.extra_meta = meta
            drugs_updated += 1

        run = await session.get(SyncRun, run_id)
        run.records_fetched = len(records)
        run.records_updated = drugs_updated
        await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
        source = await session.get(DataSource, source_id)
        source.last_synced_at = started_at
        await session.commit()

    emit(f"FDA Orange Book sync complete: scanned={len(records)} drugs_updated={drugs_updated}")
    return OrangeBookSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        records_scanned=len(records),
        drugs_updated=drugs_updated,
    )
