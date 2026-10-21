"""RatingHistory model — point-in-time Glicko-2 snapshots.

Each row records a team's rating *as it stood before* a specific game.
This is the structural guard against lookahead bias in rating features:
any query for "team X's rating before Game Y" hits this table with a
strict date filter, never the mutable 'current' rating.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from src.models import Base


class RatingHistory(Base):
    """Immutable, append-only log of Glicko-2 rating changes.

    One row per (team, game) — written at the moment a game result is
    processed, capturing the team's rating *before* the update is applied.
    """

    __tablename__ = "rating_history"
    __table_args__ = (
        Index("idx_rh_team_date", "team_id", "game_date"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    team_id: Mapped[int] = mapped_column(
        ForeignKey("teams.team_id"), nullable=False
    )
    as_of_game_id: Mapped[str] = mapped_column(
        String(10), ForeignKey("games.game_id"), nullable=False
    )
    game_date: Mapped[datetime.date] = mapped_column(nullable=False)
    rating: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)
    rd: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)
    vol: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)

    def __repr__(self) -> str:
        return (
            f"<RatingHistory team={self.team_id} "
            f"game={self.as_of_game_id} rating={self.rating}>"
        )
