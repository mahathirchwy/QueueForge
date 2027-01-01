"""Environment-based application settings."""

from functools import lru_cache

from pydantic import Field, PositiveInt, NonNegativeInt, PositiveFloat
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "QueueForge API"
    api_prefix: str = "/api/v1"
    database_url: str | None = None
    redis_url: str = "redis://localhost:6379/0"
    redis_prefix: str = Field(default="queueforge", pattern=r"^[A-Za-z0-9:_-]+$")
    max_retries: NonNegativeInt = 2
    backoff_seconds: PositiveFloat = 1
    heartbeat_seconds: PositiveInt = 5
    timeout_seconds: PositiveInt = 60
    poll_seconds: PositiveFloat = 0.5
    log_level: str = "INFO"

    model_config = SettingsConfigDict(
        env_prefix="QUEUEFORGE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
