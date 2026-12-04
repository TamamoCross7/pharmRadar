from src.intelligence.constants import EventType

AI_PHARMA_KEYWORDS: tuple[str, ...] = (
    "ai-designed",
    "ai designed",
    "ai-discovered",
    "ai discovered",
    "ai-driven",
    "ai driven",
    "ai drug",
    "artificial intelligence",
    "machine learning",
    "generative ai",
    "generative biology",
    "generative protein",
    "de novo protein",
    "de novo antibody",
    "alphafold",
    "techbio",
    "foundation model",
    "ai制药",
    "ai 制药",
    "ai辅助",
    "ai 辅助",
    "ai设计",
    "ai研发",
    "生成式ai",
    "人工智能药物",
    "人工智能制药",
    "生成式蛋白",
)

AI_DESIGN_KEYWORDS: tuple[str, ...] = (
    "ai-designed",
    "ai designed",
    "ai-discovered",
    "ai discovered",
    "generative protein",
    "de novo protein",
    "de novo antibody",
    "alphafold",
    "ai设计",
    "生成式蛋白",
)

BD_DEAL_KEYWORDS: tuple[str, ...] = (
    "collaboration",
    "strategic partnership",
    "licensing agreement",
    "license agreement",
    "license-in",
    "license-out",
    "upfront payment",
    "milestone payment",
    "milestones",
    "research collaboration",
    "co-development",
    "战略合作",
    "授权协议",
    "许可协议",
    "里程碑付款",
    "首付款",
    "平台合作",
)


def classify_ai_pharma_signal(
    title: str,
    text: str,
    *,
    is_ai_org: bool = False,
) -> tuple[bool, list[str], EventType | None]:
    """Classify whether text represents an AI Pharma signal and/or BD deal."""
    haystack = f"{title}\n{text}".lower()
    is_ai_pharma = is_ai_org or any(kw in haystack for kw in AI_PHARMA_KEYWORDS)
    is_bd_deal = any(kw in haystack for kw in BD_DEAL_KEYWORDS)

    ai_tags: list[str] = []
    if is_ai_pharma:
        ai_tags.append("ai_pharma")
        if is_bd_deal:
            ai_tags.append("ai_bd_deal")
        if any(kw in haystack for kw in AI_DESIGN_KEYWORDS):
            ai_tags.append("ai_drug_design")

    suggested_event_type = EventType.BD_DEAL if is_bd_deal else None
    return is_ai_pharma, ai_tags, suggested_event_type
