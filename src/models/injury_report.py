"""InjuryReport model — append-only log of daily injury statuses."""

from __future__ import annotations

import datetime

from sqlalchemy import BigInteger, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models import Base


class InjuryReport(Base):
    """Daily injury status snapshot for a player.

    Append-only: status changes day-to-day for the same player, so we keep
    history rather than overwriting. This allows reconstructing "what was
    known before Game X" for feature computation without lookahead bias.
    """

    __tablename__ = "injury_reports"
    __table_args__ = (
        UniqueConstraint(
            "report_date", "team_id", "player_id",
            name="uq_injury_report_date_team_player",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    report_date: Mapped[datetime.date] = mapped_column(nullable=False)
    team_id: Mapped[int] = mapped_column(
        ForeignKey("teams.team_id"), nullable=False
    )
    player_id: Mapped[int] = mapped_column(nullable=False)
    player_name: Mapped[str] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # Out | Doubtful | Questionable | Probable
    reason: Mapped[str | None]
    ingested_at: Mapped[datetime.datetime] = mapped_column(
        server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<InjuryReport {self.report_date} "
            f"{self.player_name} ({self.status})>"
        )
