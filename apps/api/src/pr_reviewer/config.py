from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables prefixed with REVIEWER_."""

    model_config = SettingsConfigDict(env_prefix="REVIEWER_", env_file=".env", extra="ignore")

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5-coder:7b"
    llm_timeout_seconds: float = Field(default=60.0, gt=0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_num_ctx: int = Field(default=8192, ge=2048)

    database_path: str = "data/reviewer.db"
    checkpoint_path: str = "data/checkpoints.db"
    chroma_path: str = "data/chroma"

    embedding_model: str = "nomic-embed-text"
    embedding_timeout_seconds: float = Field(default=120.0, gt=0)

    max_diff_size_kb: int = Field(default=1024, ge=1, le=10240)
    cors_origins: list[str] = ["http://localhost:5173"]

    github_token: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
