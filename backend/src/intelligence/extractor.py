import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass

import httpx
from pydantic import Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.exceptions import BadRequestException
from src.ingestion.config import ingestion_settings
from src.intelligence.config import IntelligenceSettings, intelligence_settings
from src.intelligence.constants import EventSeverity, EventType
from src.intelligence.models import RdEvent
from src.models import CustomModel, utc_now
from src.trials.constants import EndpointType
from src.trials.models import ClinicalResult

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str], None]

_SYSTEM_PROMPT = (
    "你是一名资深抗癌新药研发与临床情报分析师。请阅读用户提供的肿瘤药物/临床试验/监管或资讯文本，"
    "严格返回 JSON 对象（不要包含 Markdown 代码块），字段如下：\n"
    '{"zh_title": "一句话中文核心标题(<=40字)", '
    '"zh_summary": "中文要点研判摘要(<=160字，保留关键数据)", '
    '"severity": "P0|P1|P2", '
    '"event_type": '
    '"APPROVAL|PHASE_ADVANCE|RESULT_READOUT|TRIAL_TERMINATED|SAFETY_HOLD|BD_DEAL|DISCOVERY|null", '
    '"is_ai_pharma": false, '
    '"ai_tags": ["ai_pharma", "ai_bd_deal", "ai_drug_design"], '
    '"endpoints": [{"endpoint_type": "OS|PFS|ORR|DOR|CR|TRAE|OTHER", '
    '"endpoint_title": "终点名称", "metric_value": "数值如 18.5 或 45%", '
    '"unit": "单位如 months 或 %", "hazard_ratio": "如 0.68 或 null", '
    '"p_value": "如 <0.001 或 null", "arm_group": "组别或 null", '
    '"population_desc": "人群描述或 null"}]}\n'
    "如文本涉及 AI 制药/AI 辅助药物发现/生成式蛋白设计，"
    "设 is_ai_pharma=true 并填写匹配的 ai_tags（否则为 []）。"
    "如文本中没有明确临床终点数值，endpoints 返回空数组 []。"
)


class ExtractedEndpoint(CustomModel):
    """Structured clinical efficacy or safety endpoint extracted by LLM."""

    endpoint_type: EndpointType = EndpointType.OTHER
    endpoint_title: str = Field(min_length=1, max_length=255)
    metric_value: str | None = None
    unit: str | None = None
    hazard_ratio: str | None = None
    p_value: str | None = None
    arm_group: str | None = None
    population_desc: str | None = None


class LlmEventAnalysis(CustomModel):
    """Structured Chinese summary, severity rating, and endpoints from LLM."""

    zh_title: str = Field(min_length=1, max_length=300)
    zh_summary: str = Field(min_length=1, max_length=2000)
    severity: EventSeverity = EventSeverity.P2
    event_type: EventType | None = None
    is_ai_pharma: bool = False
    ai_tags: list[str] = []
    endpoints: list[ExtractedEndpoint] = []


@dataclass(slots=True)
class LlmEnrichmentSummary:
    """Outcome summary for batch LLM enrichment of R&D events."""

    processed: int = 0
    skipped: int = 0
    endpoints_inserted: int = 0
    failed: int = 0


def _strip_code_fence(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


async def analyze_text_with_llm(
    client: httpx.AsyncClient,
    *,
    title: str,
    text: str,
    settings_override: IntelligenceSettings | None = None,
) -> LlmEventAnalysis:
    """Call an OpenAI-compatible chat completions endpoint for structured extraction."""
    cfg = settings_override or intelligence_settings
    if not cfg.is_configured:
        raise BadRequestException(
            "LLM is not configured: set openai_apikey in .env first.",
            error_code="LLM_NOT_CONFIGURED",
        )

    endpoint_url = f"{cfg.openai_baseurl.rstrip('/')}/chat/completions"
    payload = {
        "model": cfg.model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": f"标题：{title}\n\n正文：{text[:4000]}"},
        ],
    }
    headers = {
        "Authorization": f"Bearer {cfg.openai_apikey}",
        "Content-Type": "application/json",
    }
    response = await client.post(
        endpoint_url,
        json=payload,
        headers=headers,
        timeout=cfg.llm_timeout_seconds,
    )
    response.raise_for_status()
    data = response.json()
    content = data["choices"][0]["message"]["content"]
    parsed = json.loads(_strip_code_fence(content))
    return LlmEventAnalysis.model_validate(parsed)


async def run_llm_event_enrichment(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    limit: int = 20,
    force: bool = False,
    settings_override: IntelligenceSettings | None = None,
    progress: ProgressCallback | None = None,
) -> LlmEnrichmentSummary:
    """Enrich unprocessed P0/P1/P2 R&D events using the configured OpenAI-compatible LLM."""
    cfg = settings_override or intelligence_settings
    if not cfg.is_configured:
        raise BadRequestException(
            "LLM is not configured: set openai_apikey in .env first.",
            error_code="LLM_NOT_CONFIGURED",
        )

    emit = progress or (lambda _msg: None)
    semaphore = asyncio.Semaphore(min(ingestion_settings.MAX_CONCURRENT_REQUESTS, 3))

    async with session_factory() as session:
        stmt = select(RdEvent).order_by(
            RdEvent.severity,
            desc(RdEvent.event_date),
            desc(RdEvent.id),
        )
        candidates: list[RdEvent] = []
        skipped = 0
        for ev in (await session.execute(stmt)).scalars():
            meta = ev.extra_meta or {}
            if not force and meta.get("llm_processed_at"):
                skipped += 1
                continue
            candidates.append(ev)
            if len(candidates) >= limit:
                break

    if not candidates:
        emit("No unprocessed R&D events remaining.")
        return LlmEnrichmentSummary(skipped=skipped)

    emit(f"Analyzing {len(candidates)} R&D events via LLM ({cfg.model})...")

    async def _worker(ev: RdEvent) -> tuple[int, LlmEventAnalysis | None]:
        try:
            async with semaphore:
                res = await analyze_text_with_llm(
                    client,
                    title=ev.title,
                    text=ev.zh_summary or ev.title,
                    settings_override=cfg,
                )
            return ev.id, res
        except Exception as exc:
            logger.warning("LLM extraction failed for event %s: %s", ev.id, exc)
            return ev.id, None

    tasks: list[asyncio.Task[tuple[int, LlmEventAnalysis | None]]] = []
    async with asyncio.TaskGroup() as tg:
        for ev in candidates:
            tasks.append(tg.create_task(_worker(ev)))

    results = [task.result() for task in tasks]
    processed_ts = utc_now().isoformat()
    processed_cnt = 0
    failed_cnt = 0
    endpoints_inserted = 0

    async with session_factory() as session:
        for event_id, analysis in results:
            if analysis is None:
                failed_cnt += 1
                continue
            ev = await session.get(RdEvent, event_id)
            if ev is None:
                continue

            ev.zh_title = analysis.zh_title[:300]
            ev.zh_summary = analysis.zh_summary[:2000]
            ev.severity = analysis.severity
            if analysis.event_type is not None:
                ev.event_type = analysis.event_type
            meta = dict(ev.extra_meta or {})
            meta["llm_processed_at"] = processed_ts
            meta["llm_model"] = cfg.model
            merged_is_ai = bool(meta.get("is_ai_pharma")) or analysis.is_ai_pharma
            if merged_is_ai:
                meta["is_ai_pharma"] = True
            existing_tags = [str(t) for t in (meta.get("ai_tags") or []) if t]
            merged_tags = list(dict.fromkeys([*existing_tags, *analysis.ai_tags]))
            if merged_is_ai and "ai_pharma" not in merged_tags:
                merged_tags.insert(0, "ai_pharma")
            if merged_tags:
                meta["ai_tags"] = merged_tags
            ev.extra_meta = meta
            processed_cnt += 1

            if ev.clinical_trial_id is not None and analysis.endpoints:
                existing_titles = set(
                    (
                        await session.execute(
                            select(ClinicalResult.endpoint_title).where(
                                ClinicalResult.clinical_trial_id == ev.clinical_trial_id
                            )
                        )
                    ).scalars()
                )
                for ep in analysis.endpoints:
                    if ep.endpoint_title in existing_titles:
                        continue
                    session.add(
                        ClinicalResult(
                            clinical_trial_id=ev.clinical_trial_id,
                            endpoint_type=ep.endpoint_type,
                            endpoint_title=ep.endpoint_title,
                            arm_group=ep.arm_group,
                            population_desc=ep.population_desc,
                            metric_value=ep.metric_value,
                            unit=ep.unit,
                            hazard_ratio=ep.hazard_ratio,
                            p_value=ep.p_value,
                            evidence_doc_id=ev.evidence_doc_id,
                            raw_excerpt=ev.zh_summary,
                        )
                    )
                    existing_titles.add(ep.endpoint_title)
                    endpoints_inserted += 1

        await session.commit()

    emit(
        f"LLM enrichment complete: processed={processed_cnt} failed={failed_cnt} "
        f"endpoints_inserted={endpoints_inserted}"
    )
    return LlmEnrichmentSummary(
        processed=processed_cnt,
        skipped=skipped,
        endpoints_inserted=endpoints_inserted,
        failed=failed_cnt,
    )
