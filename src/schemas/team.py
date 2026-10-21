"""Pydantic schemas for Team responses."""

from pydantic import BaseModel, ConfigDict
from decimal import Decimal


class TeamRead(BaseModel):
    """Full team representation for list and detail endpoints."""

    model_config = ConfigDict(from_attributes=True)

    team_id: int
    abbreviation: str
    full_name: str
    conference: str | None = None
    division: str | None = None


class TeamWithRating(TeamRead):
    """Team extended with current Glicko-2 rating — used in detail views."""

    current_rating: Decimal
    current_rd: Decimal
