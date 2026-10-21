"""Team model — static reference data for the 30 NBA teams."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.models import Base

if TYPE_CHECKING:
    from src.models.box_score import TeamBoxScore
    from src.models.game import Game


class Team(Base):
    """One row per NBA team. IDs come from nba_api, not auto-generated."""

    __tablename__ = "teams"

    team_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    abbreviation: Mapped[str] = mapped_column(String(3), nullable=False)
    full_name: Mapped[str] = mapped_column(nullable=False)
    conference: Mapped[Optional[str]] = mapped_column(String(4))
    division: Mapped[Optional[str]] = mapped_column(String(20))

    # Relationships — use foreign_keys to disambiguate the two FK paths on Game
    home_games: Mapped[list[Game]] = relationship(
        back_populates="home_team",
        foreign_keys="Game.home_team_id",
    )
    away_games: Mapped[list[Game]] = relationship(
        back_populates="away_team",
        foreign_keys="Game.away_team_id",
    )
    box_scores: Mapped[list[TeamBoxScore]] = relationship(back_populates="team")

    def __repr__(self) -> str:
        return f"<Team {self.abbreviation} ({self.team_id})>"
