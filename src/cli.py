import asyncio
from datetime import datetime
from pathlib import Path
from typing import Annotated

import httpx
import typer

from src import orm  # noqa: F401  (registers every ORM table for the CLI process)
from src.config import settings
from src.database import SessionFactory, engine
from src.drugs.normalizer import extract_entities_from_trials
from src.ingestion.chembl_uniprot import run_chembl_uniprot_enrichment
from src.ingestion.clinicaltrials import run_clinical_trials_sync
from src.ingestion.config import ingestion_settings
from src.ingestion.constants import SyncStatus
from src.ingestion.importer import sync_rss_feed
from src.ingestion.openfda import run_openfda_sync
from src.ingestion.orange_book import run_orange_book_sync
from src.ingestion.pubmed import run_pubmed_sync
from src.ingestion.sec_edgar import run_sec_edgar_sync
from src.ingestion.seeder import seed_sources_from_excel
from src.intelligence.constants import EvidenceTier
from src.intelligence.extractor import run_llm_event_enrichment
from src.intelligence.reporter import generate_weekly_report, save_weekly_report
from src.models import utc_now

app = typer.Typer(
    name="pharm-intelligence",
    help="Pharm Intelligence async CLI for seeding, ingestion, and reporting.",
    no_args_is_help=True,
)
sync_app = typer.Typer(help="Data source synchronization commands.")
report_app = typer.Typer(help="Automated R&D intelligence report commands.")

app.add_typer(sync_app, name="sync")
app.add_typer(report_app, name="report")

DATE_FORMATS = ["%Y-%m-%d"]


def _make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=ingestion_settings.HTTP_TIMEOUT_SECONDS,
        headers={"User-Agent": ingestion_settings.USER_AGENT},
    )


async def _run_seed_sources(excel_path: Path) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with SessionFactory() as session:
        report = await seed_sources_from_excel(session, excel_path)
    await engine.dispose()
    typer.echo(
        f"Seeded sources from {excel_path}: "
        f"inserted={report.inserted}, updated={report.updated}, "
        f"total={report.total}, tiers={report.by_tier}"
    )


@app.command("seed-sources")
def seed_sources(
    file: Annotated[
        Path,
        typer.Option(
            "--file",
            "-f",
            help="Path to the curated Excel workbook.",
        ),
    ] = Path("数据信息源汇总.xlsx"),
) -> None:
    """Import whitelisted oncology data sources into data_source."""
    asyncio.run(_run_seed_sources(file))


async def _run_sync_clinical_trials(
    *,
    days: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
    resume: bool,
    page_size: int,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_clinical_trials_sync(
                SessionFactory,
                client,
                days=days,
                date_from=date_from.date() if date_from else None,
                date_to=date_to.date() if date_to else None,
                resume=resume,
                page_size=page_size,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()

    typer.echo(
        f"[{summary.status}] run #{summary.run_id} window {summary.window_from}.."
        f"{summary.window_to or 'now'}: pages={summary.pages} fetched={summary.fetched} "
        f"inserted={summary.inserted} updated={summary.updated} "
        f"unchanged={summary.unchanged} events={summary.events}"
    )
    if summary.status is SyncStatus.FAILED:
        typer.echo(f"Error: {summary.error}\nFix the cause, then re-run with --resume.", err=True)
        return 1
    return 0


@sync_app.command("clinical-trials")
def sync_clinical_trials(
    days: Annotated[
        int | None,
        typer.Option("--days", min=1, help="Look back N days from today."),
    ] = None,
    date_from: Annotated[
        datetime | None,
        typer.Option("--from", formats=DATE_FORMATS, help="Window start (YYYY-MM-DD)."),
    ] = None,
    date_to: Annotated[
        datetime | None,
        typer.Option("--to", formats=DATE_FORMATS, help="Window end (YYYY-MM-DD)."),
    ] = None,
    resume: Annotated[
        bool,
        typer.Option("--resume", help="Continue the last interrupted run from its page token."),
    ] = False,
    page_size: Annotated[
        int,
        typer.Option("--page-size", min=10, max=1000, help="Studies per API request."),
    ] = 500,
) -> None:
    """Sync oncology interventional trials from ClinicalTrials.gov v2 (idempotent)."""
    exit_code = asyncio.run(
        _run_sync_clinical_trials(
            days=days,
            date_from=date_from,
            date_to=date_to,
            resume=resume,
            page_size=page_size,
        )
    )
    raise typer.Exit(exit_code)


async def _run_extract_drugs(limit: int | None) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        async with SessionFactory() as session:
            stats = await extract_entities_from_trials(session, limit=limit)
    finally:
        await engine.dispose()
    typer.echo(
        f"Extracted entities: trials={stats.trials_processed} drugs_created={stats.drugs_created} "
        f"aliases_created={stats.aliases_created} orgs_created={stats.orgs_created} "
        f"links_created={stats.links_created}"
    )


@sync_app.command("extract-drugs")
def sync_extract_drugs(
    limit: Annotated[int | None, typer.Option("--limit", min=1)] = None,
) -> None:
    """Extract normalized drugs, aliases, and sponsor organizations from synced trials."""
    asyncio.run(_run_extract_drugs(limit))


async def _run_chembl_uniprot(limit: int, force: bool) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_chembl_uniprot_enrichment(
                SessionFactory,
                client,
                limit=limit,
                force=force,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("chembl-uniprot")
def sync_chembl_uniprot(
    limit: Annotated[int, typer.Option("--limit", min=1, max=1000)] = 50,
    force: Annotated[
        bool, typer.Option("--force", help="Re-check already enriched drugs.")
    ] = False,
) -> None:
    """Enrich top oncology drugs with ChEMBL IDs, MoAs, and UniProt targets."""
    raise typer.Exit(asyncio.run(_run_chembl_uniprot(limit, force)))


async def _run_openfda(
    days: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_openfda_sync(
                SessionFactory,
                client,
                days=days,
                date_from=date_from.date() if date_from else None,
                date_to=date_to.date() if date_to else None,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("openfda")
def sync_openfda(
    days: Annotated[int | None, typer.Option("--days", min=1)] = 365,
    date_from: Annotated[
        datetime | None,
        typer.Option("--from", formats=DATE_FORMATS, help="Window start (YYYY-MM-DD)."),
    ] = None,
    date_to: Annotated[
        datetime | None,
        typer.Option("--to", formats=DATE_FORMATS, help="Window end (YYYY-MM-DD)."),
    ] = None,
) -> None:
    """Sync FDA NDA/BLA oncology approvals from openFDA Drugs@FDA."""
    raise typer.Exit(asyncio.run(_run_openfda(days, date_from, date_to)))


async def _run_pubmed(limit: int) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_pubmed_sync(
                SessionFactory,
                client,
                limit=limit,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("pubmed")
def sync_pubmed(
    limit: Annotated[int, typer.Option("--limit", min=1, max=500)] = 50,
) -> None:
    """Fetch PubMed citations linked to priority oncology trials."""
    raise typer.Exit(asyncio.run(_run_pubmed(limit)))


async def _run_sec_edgar(
    days: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_sec_edgar_sync(
                SessionFactory,
                client,
                days=days,
                date_from=date_from.date() if date_from else None,
                date_to=date_to.date() if date_to else None,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("sec-edgar")
def sync_sec_edgar(
    days: Annotated[int | None, typer.Option("--days", min=1)] = 90,
    date_from: Annotated[
        datetime | None,
        typer.Option("--from", formats=DATE_FORMATS, help="Window start (YYYY-MM-DD)."),
    ] = None,
    date_to: Annotated[
        datetime | None,
        typer.Option("--to", formats=DATE_FORMATS, help="Window end (YYYY-MM-DD)."),
    ] = None,
) -> None:
    """Sync 8-K/6-K/10-Q filings for tracked oncology biopharma companies."""
    raise typer.Exit(asyncio.run(_run_sec_edgar(days, date_from, date_to)))


async def _run_orange_book(local_file: Path | None) -> int:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_orange_book_sync(
                SessionFactory,
                client,
                local_file=local_file,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    return 0 if summary.status is SyncStatus.SUCCESS else 1


@sync_app.command("orange-book")
def sync_orange_book(
    file: Annotated[
        Path | None,
        typer.Option("--file", "-f", help="Optional local Orange Book JSON/ZIP archive."),
    ] = None,
) -> None:
    """Sync FDA Orange Book patent and exclusivity expiry dates onto approved drugs."""
    raise typer.Exit(asyncio.run(_run_orange_book(file)))


async def _run_rss(url: str, source: str, oncology_only: bool) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            async with SessionFactory() as session:
                res = await sync_rss_feed(
                    session,
                    client,
                    feed_url=url,
                    source_name=source,
                    evidence_tier=EvidenceTier.L4,
                    oncology_only=oncology_only,
                )
        finally:
            await engine.dispose()
    typer.echo(
        f"RSS sync complete: parsed={res.items_parsed} matched={res.matched_oncology} "
        f"created={res.created} skipped={res.skipped}"
    )


@sync_app.command("rss")
def sync_rss(
    url: Annotated[str, typer.Option("--url", help="RSS or Atom XML feed URL.")],
    source: Annotated[str, typer.Option("--source", help="Display source name.")] = "RSS Feed",
    oncology_only: Annotated[
        bool,
        typer.Option("--oncology-only/--all", help="Filter to oncology keywords or known drugs."),
    ] = True,
) -> None:
    """Ingest oncology news from a standard RSS/Atom XML feed."""
    asyncio.run(_run_rss(url, source, oncology_only))


async def _run_enrich_llm(limit: int, force: bool) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with _make_client() as client:
        try:
            summary = await run_llm_event_enrichment(
                SessionFactory,
                client,
                limit=limit,
                force=force,
                progress=typer.echo,
            )
        finally:
            await engine.dispose()
    typer.echo(
        f"LLM summary: processed={summary.processed} skipped={summary.skipped} "
        f"endpoints={summary.endpoints_inserted} failed={summary.failed}"
    )


@report_app.command("enrich-llm")
def report_enrich_llm(
    limit: Annotated[int, typer.Option("--limit", min=1, max=200)] = 20,
    force: Annotated[bool, typer.Option("--force")] = False,
) -> None:
    """Enrich pending R&D radar events with LLM Chinese summaries and endpoints."""
    asyncio.run(_run_enrich_llm(limit, force))


async def _run_weekly_report(days: int, output_dir: Path) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    report_dt = utc_now().date()
    try:
        async with SessionFactory() as session:
            md_text, counts = await generate_weekly_report(
                session,
                days=days,
                report_date=report_dt,
            )
    finally:
        await engine.dispose()
    out_path = save_weekly_report(md_text, report_dt, output_dir=output_dir)
    typer.echo(f"Weekly report saved to {out_path} (counts={counts})")


@report_app.command("weekly")
def report_weekly(
    days: Annotated[int, typer.Option("--days", min=1, max=365)] = 7,
    output_dir: Annotated[
        Path, typer.Option("--output-dir", help="Directory to write the Markdown report.")
    ] = Path("data/reports"),
) -> None:
    """Generate and save a Chinese Markdown oncology R&D weekly intelligence report."""
    asyncio.run(_run_weekly_report(days, output_dir))


if __name__ == "__main__":
    app()
