import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.ingestion.rss_feeds import (
    AUTHORITATIVE_RSS_FEEDS,
    RssFeedSpec,
    run_rss_batch_sync,
    select_rss_feeds,
)
from src.intelligence.constants import EvidenceTier
from src.intelligence.models import EvidenceDoc


def _rss_xml(title: str, link: str, desc: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" ?>
    <rss version="2.0">
      <channel>
        <title>Test Feed</title>
        <item>
          <title>{title}</title>
          <link>{link}</link>
          <description>{desc}</description>
          <pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate>
        </item>
      </channel>
    </rss>"""


def test_authoritative_rss_registry_metadata() -> None:
    codes = [spec.code for spec in AUTHORITATIVE_RSS_FEEDS]
    assert len(codes) == len(set(codes))
    categories = {spec.category for spec in AUTHORITATIVE_RSS_FEEDS}
    assert categories == {"regulatory", "newswire", "journal", "media"}
    for spec in AUTHORITATIVE_RSS_FEEDS:
        assert spec.url.startswith("https://")
        assert spec.name.strip()

    reg_feeds = select_rss_feeds(categories=["regulatory"])
    assert len(reg_feeds) == 4
    assert all(f.category == "regulatory" for f in reg_feeds)

    ema_only = select_rss_feeds(codes=["ema_news"])
    assert [f.code for f in ema_only] == ["ema_news"]


async def test_run_rss_batch_sync_isolates_failures_and_is_idempotent(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    custom_feeds = (
        RssFeedSpec(
            code="reg_feed",
            name="FDA Oncology",
            url="https://mock.local/fda.xml",
            category="regulatory",
            evidence_tier=EvidenceTier.L1,
            oncology_only=True,
        ),
        RssFeedSpec(
            code="journal_feed",
            name="Lancet Oncology",
            url="https://mock.local/lancet.xml",
            category="journal",
            evidence_tier=EvidenceTier.L2,
            oncology_only=False,
        ),
        RssFeedSpec(
            code="broken_feed",
            name="Broken Media",
            url="https://mock.local/broken.xml",
            category="media",
            evidence_tier=EvidenceTier.L4,
            oncology_only=True,
        ),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://mock.local/fda.xml":
            xml = """<?xml version="1.0" encoding="UTF-8" ?>
            <rss version="2.0">
              <channel>
                <title>FDA</title>
                <item>
                  <title>FDA approves new lung cancer therapy</title>
                  <link>https://mock.local/fda/1</link>
                  <description>Oncology approval announcement.</description>
                  <pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate>
                </item>
                <item>
                  <title>FDA recalls contaminated eye drops</title>
                  <link>https://mock.local/fda/2</link>
                  <description>Ophthalmology product recall.</description>
                  <pubDate>Tue, 01 Dec 2026 09:00:00 GMT</pubDate>
                </item>
              </channel>
            </rss>"""
            return httpx.Response(200, text=xml)
        if url == "https://mock.local/lancet.xml":
            return httpx.Response(
                200,
                text=_rss_xml(
                    "Phase 3 overall survival update in solid tumors",
                    "https://mock.local/lancet/1",
                    "Clinical trial results published.",
                ),
            )
        if url == "https://mock.local/broken.xml":
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = await run_rss_batch_sync(session_factory, client, feeds=custom_feeds)
        assert first.feeds_attempted == 3
        assert first.feeds_succeeded == 2
        assert first.feeds_failed == 1
        assert first.total_parsed == 3
        assert first.total_matched == 2
        assert first.total_created == 2
        assert first.total_skipped == 0

        # Re-run working feeds -> idempotent
        second = await run_rss_batch_sync(
            session_factory,
            client,
            feeds=custom_feeds[:2],
        )
        assert second.feeds_succeeded == 2
        assert second.feeds_failed == 0
        assert second.total_created == 0
        assert second.total_skipped == 2

    async with session_factory() as session:
        docs = list((await session.execute(select(EvidenceDoc))).scalars())
        assert len(docs) == 2
        tiers_by_source = {d.source_name: d.evidence_tier for d in docs}
        assert tiers_by_source["FDA Oncology"] == EvidenceTier.L1
        assert tiers_by_source["Lancet Oncology"] == EvidenceTier.L2
