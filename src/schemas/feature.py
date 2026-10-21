"""Pydantic schemas for feature store responses.

Grouped sub-objects (GlickoSnapshot, FourFactorsSnapshot) map 1:1 to
glassmorphism UI cards — the frontend renders each as a self-contained
visual block without cherry-picking fields from a flat object.
"""

import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class GlickoSnapshot(BaseModel):
    """Glicko-2 rating at a point in time."""

    rating: Decimal
    rd: Decimal


class FourFactorsSnapshot(BaseModel):
    """One side's EWMA Four Factors metrics.

    Reused for both team and opponent within a FeatureRead.
    """

    ewma_efg_pct: Decimal | None = None
    ewma_tov_pct: Decimal | None = None
    ewma_oreb_pct: Decimal | None = None
    ewma_ftr: Decimal | None = None


class FeatureRead(BaseModel):
    """Complete pre-game feature snapshot for one team in one game.

    Structured with nested objects for clean frontend consumption:
    - ``glicko`` / ``opponent_glicko`` → rating cards
    - ``four_factors`` / ``opponent_four_factors`` → stat comparison cards
    """

    model_config = ConfigDict(from_attributes=True)

    game_id: str
    team_id: int
    opponent_id: int
    game_date: datetime.date
    is_home: bool

    # Nested rating snapshots
    glicko: GlickoSnapshot
    opponent_glicko: GlickoSnapshot

    # Nested EWMA metrics
    four_factors: FourFactorsSnapshot
    opponent_four_factors: FourFactorsSnapshot

    # Situational
    rest_days: int | None = None
    is_back_to_back: bool | None = None
    opp_rest_days: int | None = None
    opp_is_back_to_back: bool | None = None

    # Labels — null for upcoming games
    won: bool | None = None
    point_diff: int | None = None
