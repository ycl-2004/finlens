"""Typed application settings loaded from environment variables or .env."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings instance."""
    return Settings()
