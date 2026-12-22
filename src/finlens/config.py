"""Typed application settings loaded from environment variables or .env."""

import logging
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# pgvector builds the HNSW index on `filing_chunks.embedding` for at most 2,000 dimensions
MIN_EMBEDDING_DIM = 64
MAX_EMBEDDING_DIM = 2000


class Settings(BaseSettings):
    """Global FinLens runtime configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Persistence (isolated Docker pgvector on port 5433 by default)
    database_url: str = Field(
        default="postgresql://finlens:finlens_dev@localhost:5433/finlens",
        alias="DATABASE_URL",
    )

    # SEC EDGAR fair-access User-Agent
    sec_user_agent: str = Field(
        default="FinLens research@example.com",
        alias="SEC_USER_AGENT",
    )
    sec_rate_limit_rps: float = Field(default=8.0, alias="SEC_RATE_LIMIT_RPS", gt=0.0, le=10.0)

    # Daily UTC deadline. FinLens catches up once on startup if the snapshot is older.
    market_refresh_hour_utc: int = Field(default=10, alias="MARKET_REFRESH_HOUR_UTC", ge=0, le=23)

    # Federal Reserve FRED API (optional; falls back cleanly when unset)
    fred_api_key: str = Field(default="", alias="FRED_API_KEY")

    # OpenAI-compatible LLM provider (DeepSeek V4/V4.1 default)
    llm_base_url: str = Field(default="https://api.deepseek.com/v1", alias="LLM_BASE_URL")
    llm_api_key: str = Field(default="", alias="LLM_API_KEY")
    llm_fast_model: str = Field(default="deepseek-flash", alias="LLM_FAST_MODEL")
    llm_strong_model: str = Field(default="deepseek-flash", alias="LLM_STRONG_MODEL")
    llm_fast_reasoning_effort: Literal["none", "low", "high", "max"] = Field(
        default="none", alias="LLM_FAST_REASONING_EFFORT"
    )
    llm_strong_reasoning_effort: Literal["none", "low", "high", "max"] = Field(
        default="low", alias="LLM_STRONG_REASONING_EFFORT"
    )

    # Embedding provider (local bge-small-en-v1.5 default because DeepSeek has no /embeddings)
    embedding_provider: Literal["local", "openai"] = Field(
        default="local", alias="EMBEDDING_PROVIDER"
    )
    embedding_model: str = Field(default="BAAI/bge-small-en-v1.5", alias="EMBEDDING_MODEL")
    embedding_dim: int = Field(
        default=384, alias="EMBEDDING_DIM", ge=MIN_EMBEDDING_DIM, le=MAX_EMBEDDING_DIM
    )
    embedding_api_key: str = Field(default="", alias="EMBEDDING_API_KEY")
    embedding_base_url: str = Field(default="https://api.openai.com/v1", alias="EMBEDDING_BASE_URL")

    # One report job of `finlens serve`, up to where saving begins. Past it the job fails.
    report_time_limit_seconds: float = Field(
        default=900.0, alias="REPORT_TIME_LIMIT_SECONDS", gt=0.0
    )

    # What `finlens serve` writes to its log
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        default="INFO", alias="LOG_LEVEL"
    )

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_case_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @property
    def model_key_configured(self) -> bool:
        return bool(self.llm_api_key.strip())

    @property
    def sec_user_agent_is_placeholder(self) -> bool:
        """example.com is reserved: the default and .env.example's value name no real contact."""
        return "@example.com" in self.sec_user_agent.lower()

    def setup_warnings(self, *, writes_reports: bool = True) -> list[str]:
        """The settings a server should name at startup, because requests will fail on them.

        A server that never calls the model passes `writes_reports=False`.
        """
        warnings: list[str] = []
        if self.sec_user_agent_is_placeholder:
            warnings.append(
                "SEC_USER_AGENT still holds the example contact. SEC asks for a real one and may "
                "refuse requests: set it in .env."
            )
        if writes_reports and not self.model_key_configured:
            warnings.append(
                "LLM_API_KEY is empty: no report can be generated until it is set in .env."
            )
        return warnings


def configure_logging(level: str) -> None:
    """Timestamped log lines on stderr for a server. Calling it again changes nothing."""
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Their lines carry whole request URLs, and FRED takes its API key as a query parameter
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings instance."""
    return Settings()
