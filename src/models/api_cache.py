"""ApiCache model — key-value cache for nba_api responses.

Aggressive caching layer: any data already fetched today is never
re-requested. Keyed by a descriptive string (e.g. "games:2026-01-15"),
payload stored as JSONB for flexible structure.
"""

from __future__ import annotations

import datetime

from sqlalchemy import String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.models import Base


class ApiCache(Base):
    """Simple cache table for external API responses.

    Used by the ingestion layer to avoid redundant nba_api calls.
    TTL is enforced at query time, not via DB expiry.
    """

    __tablename__ = "api_cache"

    cache_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    fetched_at: Mapped[datetime.datetime] = mapped_column(
        server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<ApiCache key={self.cache_key!r}>"
