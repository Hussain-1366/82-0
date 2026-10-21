"""TeamGameFeature model — the canonical feature store.

One row per (game, team). Every feature column is explicitly "as of before
this game" — this is the structural enforcement of lookahead prevention.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import ForeignKey, Index, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models import Base


class TeamGameFeature(Base):
    """Pre-computed features for a team entering a specific game.

    Two rows exist per game (one per side). Features represent the state
    of knowledge *before* the game starts. Labels (``won``, ``point_diff``)
    are NULL until the game is final and are backfilled by Step 2.5 of
    the daily pipeline.
    """

    __tablename__ = "team_game_features"
    __table_args__ = (
        Index("idx_tgf_date", "game_date"),
        Index("idx_tgf_team", "team_id", "game_date"),
    )

    game_id: Mapped[str] = mapped_column(
        String(10), ForeignKey("games.game_id"), primary_key=True
    )
    team_id: Mapped[int] = mapped_column(
        ForeignKey("teams.team_id"), primary_key=True
    )
    opponent_id: Mapped[int] = mapped_column(
        ForeignKey("teams.team_id"), nullable=False
    )
    game_date: Mapped[datetime.date] = mapped_column(nullable=False)
    is_home: Mapped[bool] = mapped_column(nullable=False)

    # --- Rating features (pre-game Glicko-2) ---
    glicko_rating: Mapped[Decimal] = mapped_column(
        Numeric(8, 3), nullable=False
    )
    glicko_rd: Mapped[Decimal] = mapped_column(
        Numeric(8, 3), nullable=False
    )
    opp_glicko_rating: Mapped[Decimal] = mapped_column(
        Numeric(8, 3), nullable=False
    )
    opp_glicko_rd: Mapped[Decimal] = mapped_column(
        Numeric(8, 3), nullable=False
    )

    # --- Rolling EWMA Four Factors (pre-game) ---
    ewma_efg_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 4))
    ewma_tov_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 4))
    ewma_oreb_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 4))
    ewma_ftr: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 4))
    opp_ewma_efg_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 4))
    opp_ewma_tov_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 4))
    opp_ewma_oreb_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 4))
    opp_ewma_ftr: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 4))

    # --- Situational ---
    rest_days: Mapped[Optional[int]]
    is_back_to_back: Mapped[Optional[bool]]
    opp_rest_days: Mapped[Optional[int]]
    opp_is_back_to_back: Mapped[Optional[bool]]

    # --- Labels (NULL until game is final — backfilled by Step 2.5) ---
    won: Mapped[Optional[bool]]
    point_diff: Mapped[Optional[int]]

    computed_at: Mapped[datetime.datetime] = mapped_column(
        server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<TeamGameFeature {self.game_id} "
            f"team={self.team_id} home={self.is_home}>"
        )
