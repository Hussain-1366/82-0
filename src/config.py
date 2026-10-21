"""Application configuration via environment variables.

All settings are loaded from environment variables (or .env file) using
Pydantic Settings. The single `get_settings()` function provides a cached
singleton — import it wherever config values are needed.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the 82-0 platform.

    Values are read from environment variables. For local development,
    copy `.env.example` to `.env` and fill in your values.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database
    database_url: str = (
        "postgresql+psycopg://nba:changeme@localhost:5432/eighty_two_zero"
    )

    # Logging
    log_level: str = "INFO"

    # nba_api rate limiting (requests per second)
    nba_api_rate_limit: float = 1.0

    # EWMA half-life in number of games (not days)
    ewma_half_life: int = 10

    # APScheduler: daily pipeline run time (24h format)
    pipeline_schedule_hour: int = 4
    pipeline_schedule_minute: int = 0


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings singleton."""
    return Settings()
