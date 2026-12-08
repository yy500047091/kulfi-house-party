from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Kulfi House Party"
    app_env: str = "development"
    debug: bool = False

    secret_key: str = Field(
        default="dev-insecure-change-me-in-production-32bytes",
        min_length=16,
    )
    access_token_expire_minutes: int = 60 * 24 * 7  # 7 days

    database_url: str = "postgresql+asyncpg://kulfi:kulfi_dev_password@postgres:5432/kulfi_party"
    db_echo: bool = False
    db_pool_size: int = 10
    db_max_overflow: int = 20

    redis_url: str = "redis://redis:6379/0"
    room_state_ttl_seconds: int = 14400  # 4 hours
    couple_invite_ttl_hours: int = 24
    ws_heartbeat_interval_seconds: float = 5.0
    default_question_duration_seconds: int = 20

    # AI settings (used in Milestone 3)
    llm_provider: str = "gemini"
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    ai_model_name: str = "gemini-2.5-flash"

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance so config is parsed once per process."""
    return Settings()
