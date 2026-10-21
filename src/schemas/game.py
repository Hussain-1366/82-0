"""Pydantic schemas for Game responses."""

import datetime

from pydantic import BaseModel, ConfigDict

from src.schemas.team import TeamRead


class GameRead(BaseModel):
    """Full game representation with nested team objects.

    The frontend receives complete team data inline — no secondary
    requests needed to resolve team names or abbreviations.
    """

    model_config = ConfigDict(from_attributes=True)

    game_id: str
    game_date: datetime.date
    season: str
    season_type: str
    home_team: TeamRead
    away_team: TeamRead
    home_score: int | None = None
    away_score: int | None = None
    status: str


class GameBrief(BaseModel):
    """Minimal game info for list contexts and nested references."""

    model_config = ConfigDict(from_attributes=True)

    game_id: str
    game_date: datetime.date
    status: str
