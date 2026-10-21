"""Pydantic schemas for Glicko-2 rating history responses."""

import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from src.schemas.team import TeamRead


class RatingPoint(BaseModel):
    """Single data point in a team's rating time series.

    Ready for charting libraries (D3, Chart.js, Recharts) — the frontend
    can map the ``history`` array directly to a line chart without
    transformation.
    """

    model_config = ConfigDict(from_attributes=True)

    game_date: datetime.date
    rating: Decimal
    rd: Decimal


class RatingTimeSeries(BaseModel):
    """A team's full Glicko-2 rating history for charting."""

    team: TeamRead
    history: list[RatingPoint]
