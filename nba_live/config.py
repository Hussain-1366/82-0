"""Live-pipeline configuration via environment variables.

All values have sensible defaults so the worker starts with minimal
configuration.  Copy ``.env.example`` and set at minimum
``ALERT_TELEGRAM_TOKEN`` + ``ALERT_TELEGRAM_CHAT_ID`` (or leave blank
to disable Telegram alerts).

Answers to §15 open decisions baked in as defaults:
  - Q1: Laptop (user accepted risk).
  - Q2: Local Docker Postgres (Phase 1; Phase 0 DB-free).
  - Q3: Glicko regressed toward 1500 at season start; EWMA cold-start.
  - Q4: Two freeze points — T-20 ('pregame') and T-5 ('close').
  - Q5: Telegram bot.
  - Q6: Fixed string 'fold5-2024-25'.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LiveSettings(BaseSettings):
    """Settings for the nba_live ingestion worker."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ------------------------------------------------------------------ #
    # Polling intervals                                                    #
    # ------------------------------------------------------------------ #
    live_poll_seconds: int = 15
    """Interval (seconds) between box-score + play-by-play polls during LIVE."""

    scoreboard_poll_seconds: int = 60
    """Interval (seconds) between scoreboard polls in the discovery loop."""

    pretip_poll_start_minutes: int = 90
    """Start polling box-score detail N minutes before scheduled tip-off."""

    pregame_freeze_minutes: int = 20
    """Freeze the primary pregame prediction N minutes before tip-off."""

    pregame_freeze_close_minutes: int = 5
    """Freeze a second 'close' prediction N minutes before tip-off (§15 Q4)."""

    final_stable_polls: int = 3
    """Number of consecutive unchanged polls before a game is considered FINAL."""

    # ------------------------------------------------------------------ #
    # HTTP                                                                 #
    # ------------------------------------------------------------------ #
    http_timeout_seconds: float = 10.0
    """httpx request timeout in seconds."""

    max_concurrency: int = 4
    """Maximum simultaneous outbound HTTP requests."""

    nba_cdn_base_url: str = "https://cdn.nba.com"
    """Base URL for the NBA CDN.  Override in tests to point at a mock server."""

    # ------------------------------------------------------------------ #
    # Storage                                                              #
    # ------------------------------------------------------------------ #
    archive_dir: str = "./archive"
    """Root directory for raw gz JSON archives."""

    predictions_dir: str = "./predictions"
    """Root directory for Phase 0 pregame prediction JSON files."""

    # ------------------------------------------------------------------ #
    # Alerting — Telegram (§15 Q5)                                        #
    # ------------------------------------------------------------------ #
    alert_telegram_token: str = ""
    """Telegram bot token.  Leave blank to disable Telegram alerts."""

    alert_telegram_chat_id: str = ""
    """Telegram chat ID to send alerts to."""

    alert_no_data_minutes: int = 5
    """Alert if no successful fetch for this many minutes while a game is live."""

    # ------------------------------------------------------------------ #
    # Model versioning (§15 Q6)                                           #
    # ------------------------------------------------------------------ #
    model_version: str = "fold5-2024-25"
    """Immutable label stamped on every prediction row."""

    # ------------------------------------------------------------------ #
    # Logging                                                              #
    # ------------------------------------------------------------------ #
    log_level: str = "INFO"

    # ------------------------------------------------------------------ #
    # Validators                                                           #
    # ------------------------------------------------------------------ #
    @field_validator("live_poll_seconds", "scoreboard_poll_seconds", mode="before")
    @classmethod
    def _positive_int(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("Poll interval must be positive")
        return v


@lru_cache(maxsize=1)
def get_live_settings() -> LiveSettings:
    """Return a cached LiveSettings singleton."""
    return LiveSettings()
