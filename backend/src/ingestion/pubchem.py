import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.drugs import service as drug_service
from src.drugs.constants import AliasType, DrugModality, EntityType, ReviewStatus
from src.drugs.models import Drug, EntityAlias
from src.ingestion import service as ingestion_service
from src.ingestion.constants import SyncStatus
from src.ingestion.http import request_json_with_retry
from src.ingestion.models import DataSource, SyncRun
from src.models import utc_now
from src.trials.models import TrialDrug

logger = logging.getLogger(__name__)

SOURCE_CODE = "pubchem"
PUBCHEM_PROPERTY_URL = (
    "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{name}/property/"
    "CanonicalSMILES,IsomericSMILES,InChIKey,MolecularFormula,MolecularWeight/JSON"
)
PUBCHEM_SYNONYMS_URL = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/{cid}/synonyms/JSON"

ELIGIBLE_MODALITIES: tuple[str, ...] = (
    DrugModality.SMALL_MOLECULE.value,
    DrugModality.PROTAC.value,
    DrugModality.OTHER.value,
)

ProgressCallback = Callable[[str], None]


@dataclass(slots=True)
class PubChemPayload:
    """HTTP-fetched chemical structure & synonym result for one drug."""

    drug_id: int
    found: bool
    cid: str | None = None
    canonical_smiles: str | None = None
    isomeric_smiles: str | None = None
    inchikey: str | None = None
    molecular_formula: str | None = None
    molecular_weight: str | None = None
    synonyms: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass(slots=True)
class PubChemSummary:
    """Outcome summary of a PubChem enrichment run."""

    status: SyncStatus
    run_id: int
    checked: int = 0
    found: int = 0
    not_found: int = 0
    aliases_added: int = 0
    error: str | None = None


async def _fetch_pubchem_for_drug(
    client: httpx.AsyncClient,
    drug_id: int,
    candidate_names: list[str],
    semaphore: asyncio.Semaphore,
    *,
    delay_seconds: float,
    backoff_base: float,
) -> PubChemPayload:
    """Query PubChem PUG-REST for chemical properties and synonyms."""
    try:
        props: dict[str, Any] | None = None
        for name in candidate_names:
            encoded = quote(name.strip(), safe="")
            if not encoded:
                continue
            try:
                data = await request_json_with_retry(
                    client,
                    PUBCHEM_PROPERTY_URL.format(name=encoded),
                    semaphore=semaphore,
                    backoff_base=backoff_base,
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    if delay_seconds > 0:
                        await asyncio.sleep(delay_seconds)
                    continue
                raise

            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)

            entries = (data.get("PropertyTable") or {}).get("Properties") or []
            if entries:
                props = entries[0]
                break

        if props is None or props.get("CID") is None:
            return PubChemPayload(drug_id=drug_id, found=False)

        cid = str(props["CID"]).strip()
        canonical_smiles = props.get("CanonicalSMILES") or props.get("ConnectivitySMILES")
        isomeric_smiles = props.get("IsomericSMILES") or props.get("SMILES")
        inchikey = props.get("InChIKey")
        formula = props.get("MolecularFormula")
        weight = props.get("MolecularWeight")

        synonyms: list[str] = []
        try:
            syn_data = await request_json_with_retry(
                client,
                PUBCHEM_SYNONYMS_URL.format(cid=quote(cid, safe="")),
                semaphore=semaphore,
                backoff_base=backoff_base,
            )
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)
            info_list = (syn_data.get("InformationList") or {}).get("Information") or []
            if info_list:
                raw_syns = info_list[0].get("Synonym") or []
                for syn in raw_syns:
                    cleaned = str(syn).strip()
                    if 2 <= len(cleaned) <= 80:
                        synonyms.append(cleaned)
                    if len(synonyms) >= 10:
                        break
        except httpx.HTTPError:
            pass

        return PubChemPayload(
            drug_id=drug_id,
            found=True,
            cid=cid,
            canonical_smiles=str(canonical_smiles) if canonical_smiles else None,
            isomeric_smiles=str(isomeric_smiles) if isomeric_smiles else None,
            inchikey=str(inchikey) if inchikey else None,
            molecular_formula=str(formula) if formula else None,
            molecular_weight=str(weight) if weight is not None else None,
            synonyms=synonyms,
        )
    except Exception as exc:
        return PubChemPayload(
            drug_id=drug_id,
            found=False,
            error=f"{type(exc).__name__}: {exc}",
        )


async def run_pubchem_enrichment(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    limit: int = 50,
    force: bool = False,
    delay_seconds: float = 0.25,
    backoff_base: float = 1.0,
    progress: ProgressCallback | None = None,
) -> PubChemSummary:
    """Enrich eligible small-molecule drugs with PubChem CID, SMILES, and synonyms."""
    emit = progress or (lambda _msg: None)
    semaphore = asyncio.Semaphore(2)

    async with session_factory() as session:
        source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
        if source is None:
            raise RuntimeError(
                f"Data source '{SOURCE_CODE}' is not registered; run `seed-sources` first."
            )

        stmt = (
            select(Drug)
            .outerjoin(TrialDrug, TrialDrug.drug_id == Drug.id)
            .where(Drug.modality.in_(ELIGIBLE_MODALITIES))
            .group_by(Drug.id)
            .order_by(desc(func.count(TrialDrug.id)), Drug.id)
        )
        if not force:
            stmt = stmt.where(Drug.pubchem_cid.is_(None))

        all_candidates = list((await session.execute(stmt)).scalars())
        if force:
            candidates = all_candidates[:limit]
        else:
            candidates = [
                d for d in all_candidates if not (d.extra_meta or {}).get("pubchem_checked")
            ][:limit]

        candidate_ids = [d.id for d in candidates]
        aliases_by_drug: dict[int, list[str]] = {d.id: [d.canonical_name] for d in candidates}
        if candidate_ids:
            alias_rows = (
                await session.execute(
                    select(EntityAlias).where(
                        EntityAlias.entity_type == EntityType.DRUG,
                        EntityAlias.entity_id.in_(candidate_ids),
                    )
                )
            ).scalars()
            for row in alias_rows:
                names = aliases_by_drug[row.entity_id]
                if row.alias not in names:
                    names.append(row.alias)

        run = await ingestion_service.start_sync_run(
            session,
            source,
            {"limit": limit, "force": force, "candidates": len(candidates)},
        )
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    if not candidates:
        async with session_factory() as session:
            run = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
            await session.commit()
        emit("No eligible drugs remaining for PubChem enrichment.")
        return PubChemSummary(status=SyncStatus.SUCCESS, run_id=run_id)

    emit(f"Enriching {len(candidates)} drugs via PubChem...")
    tasks: list[asyncio.Task[PubChemPayload]] = []
    async with asyncio.TaskGroup() as tg:
        for drug in candidates:
            tasks.append(
                tg.create_task(
                    _fetch_pubchem_for_drug(
                        client,
                        drug.id,
                        aliases_by_drug[drug.id][:4],
                        semaphore,
                        delay_seconds=delay_seconds,
                        backoff_base=backoff_base,
                    )
                )
            )
    results = [task.result() for task in tasks]

    found_cnt = 0
    not_found_cnt = 0
    aliases_added = 0
    checked_ts = utc_now().isoformat()

    async with session_factory() as session:
        existing_alias_keys: set[str] = set(
            (
                await session.execute(
                    select(EntityAlias.normalized_key).where(
                        EntityAlias.entity_type == EntityType.DRUG
                    )
                )
            ).scalars()
        )

        for payload in results:
            if payload.error is not None:
                logger.warning(
                    "PubChem lookup error for drug_id=%s: %s",
                    payload.drug_id,
                    payload.error,
                )
                continue

            drug = await session.get(Drug, payload.drug_id)
            if drug is None:
                continue

            meta = dict(drug.extra_meta or {})
            meta["pubchem_checked"] = True
            meta["pubchem_checked_at"] = checked_ts

            if not payload.found or not payload.cid:
                drug.extra_meta = meta
                not_found_cnt += 1
                continue

            found_cnt += 1
            drug.pubchem_cid = payload.cid[:64]
            meta["pubchem"] = {
                "cid": payload.cid,
                "canonical_smiles": payload.canonical_smiles,
                "isomeric_smiles": payload.isomeric_smiles,
                "inchikey": payload.inchikey,
                "molecular_formula": payload.molecular_formula,
                "molecular_weight": payload.molecular_weight,
            }
            drug.extra_meta = meta

            for syn in payload.synonyms:
                norm_key = drug_service.normalize_alias_key(syn)
                if not norm_key or norm_key in existing_alias_keys:
                    continue
                session.add(
                    EntityAlias(
                        entity_type=EntityType.DRUG,
                        entity_id=drug.id,
                        alias=syn[:255],
                        normalized_key=norm_key,
                        alias_type=AliasType.SYNONYM,
                        source_name="pubchem",
                        confidence=1.0,
                        review_status=ReviewStatus.AUTO,
                    )
                )
                existing_alias_keys.add(norm_key)
                aliases_added += 1

        run = await session.get(SyncRun, run_id)
        run.records_fetched = len(results)
        run.records_updated = found_cnt
        await ingestion_service.finish_sync_run(session, run, status=SyncStatus.SUCCESS)
        source = await session.get(DataSource, source_id)
        source.last_synced_at = started_at
        await session.commit()

    emit(
        f"PubChem enrichment complete: checked={len(results)} found={found_cnt} "
        f"not_found={not_found_cnt} aliases_added={aliases_added}"
    )
    return PubChemSummary(
        status=SyncStatus.SUCCESS,
        run_id=run_id,
        checked=len(results),
        found=found_cnt,
        not_found=not_found_cnt,
        aliases_added=aliases_added,
    )
