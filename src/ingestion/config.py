from pydantic_settings import BaseSettings, SettingsConfigDict


class IngestionSettings(BaseSettings):
    """Ingestion HTTP client & rate-limiting configuration."""

    model_config = SettingsConfigDict(env_prefix="INGESTION_", env_file=".env", extra="ignore")

    USER_AGENT: str = "PharmIntelligence/0.1 (oncology-research-platform)"
    HTTP_TIMEOUT_SECONDS: float = 30.0
    MAX_CONCURRENT_REQUESTS: int = 4
    NCBI_API_KEY: str | None = None


ingestion_settings = IngestionSettings()
