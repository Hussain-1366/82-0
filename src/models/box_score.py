"""TeamBoxScore model — team-level box score stats, one row per (game, team)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.models import Base

if TYPE_CHECKING:
    from src.models.game import Game
    from src.models.team import Team


class TeamBoxScore(Base):
    """Aggregate box score for one team in one game.

    Player-level stats are out of scope for V1 — this stores only the
    team totals needed to compute the Four Factors.
    """

    __tablename__ = "team_box_scores"

    game_id: Mapped[str] = mapped_column(
        String(10), ForeignKey("games.game_id"), primary_key=True
    )
    team_id: Mapped[int] = mapped_column(
        ForeignKey("teams.team_id"), primary_key=True
    )

    # Shooting
    fgm: Mapped[Optional[int]]
    fga: Mapped[Optional[int]]
    fg3m: Mapped[Optional[int]]
    fg3a: Mapped[Optional[int]]
    ftm: Mapped[Optional[int]]
    fta: Mapped[Optional[int]]

    # Rebounds
    oreb: Mapped[Optional[int]]
    dreb: Mapped[Optional[int]]

    # Other
    ast: Mapped[Optional[int]]
    stl: Mapped[Optional[int]]
    blk: Mapped[Optional[int]]
    tov: Mapped[Optional[int]]
    pf: Mapped[Optional[int]]
    pts: Mapped[Optional[int]]

    # Relationships
    game: Mapped[Game] = relationship(back_populates="box_scores")
    team: Mapped[Team] = relationship(back_populates="box_scores")

    def __repr__(self) -> str:
        return f"<TeamBoxScore {self.game_id} team={self.team_id} pts={self.pts}>"
