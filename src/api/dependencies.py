"""Shared FastAPI dependencies for API routers."""

from __future__ import annotations

import datetime
from typing import Annotated

from fastapi import Query


# --- Pagination ---

def pagination_params(
    skip: Annotated[int, Query(ge=0, description="Number of records to skip")] = 0,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Max records to return")
    ] = 25,
) -> dict[str, int]:
    """Common pagination parameters for list endpoints."""
    return {"skip": skip, "limit": limit}


# --- Date filters ---

def date_range_params(
    date_from: Annotated[
        datetime.date | None,
        Query(description="Start date (inclusive), ISO format"),
    ] = None,
    date_to: Annotated[
        datetime.date | None,
        Query(description="End date (inclusive), ISO format"),
    ] = None,
) -> dict[str, datetime.date | None]:
    """Common date range filter for game/feature endpoints."""
    return {"date_from": date_from, "date_to": date_to}
