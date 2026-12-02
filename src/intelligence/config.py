from pydantic_settings import BaseSettings, SettingsConfigDict


class IntelligenceSettings(BaseSettings):
    """OpenAI-compatible LLM configuration loaded from .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
    )

    openai_baseurl: str = "https://api.openai.com/v1"
    openai_apikey: str = ""
    model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 45.0

    @property
    def is_configured(self) -> bool:
        """Return True when a non-empty API key is configured."""
        return bool(self.openai_apikey.strip())


intelligence_settings = IntelligenceSettings()
