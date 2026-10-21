"""Game model — one row per NBA game, immutable once status='final'."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.models import Base

if TYPE_CHECKING:
    from src.models.box_score import TeamBoxScore
    from src.models.team import Team


class Game(Base):
    """A single NBA game.

    Scores are NULL until the game is final. Once ``status`` is set to
    ``'final'``, the row must never be UPDATEd — this is the immutability
    contract that downstream feature computation depends on.
    """

    __tablename__ = "games"
    __table_args__ = (
        Index("idx_games_date", "game_date"),
        Index("idx_games_season", "season", "season_type"),
    )

    game_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    game_date: Mapped[datetime.date] = mapped_column(nullable=False)
    season: Mapped[str] = mapped_column(String(7), nullable=False)
    season_type: Mapped[str] = mapped_column(String(20), nullable=False)
    is_tournament: Mapped[bool] = mapped_column(server_default="false", nullable=False)
    home_team_id: Mapped[int] = mapped_column(
        ForeignKey("teams.team_id"), nullable=False
    )
    away_team_id: Mapped[int] = mapped_column(
        ForeignKey("teams.team_id"), nullable=False
    )
    home_score: Mapped[Optional[int]]
    away_score: Mapped[Optional[int]]
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="scheduled"
    )
    ingested_at: Mapped[datetime.datetime] = mapped_column(
        server_default=func.now(), nullable=False
    )

    # Relationships
    home_team: Mapped[Team] = relationship(
        back_populates="home_games", foreign_keys=[home_team_id]
    )
    away_team: Mapped[Team] = relationship(
        back_populates="away_games", foreign_keys=[away_team_id]
    )
    box_scores: Mapped[list[TeamBoxScore]] = relationship(back_populates="game")

    def __repr__(self) -> str:
        return f"<Game {self.game_id} {self.game_date}>"
