"""Audit script for nba_api backfill verification.

Iterates over a date range, compares the API scoreboard against the DB,
and reports any missing games, missing box scores, or count mismatches.

Usage:
    python -m scripts.audit_nba_api_backfill
    python -m scripts.audit_nba_api_backfill 2020-12-22 2021-10-25
"""

from __future__ import annotations

import datetime
import sys

import structlog

from src.database import SessionLocal
from src.ingestion.game_fetcher import fetch_games_for_date
from src.models.box_score import TeamBoxScore
from src.models.game import Game

logger = structlog.get_logger()

DEFAULT_START = datetime.date(2020, 12, 22)


def audit_backfill(start: datetime.date, end: datetime.date) -> dict:
    session = SessionLocal()
    total_dates = (end - start).days + 1
    total_scoreboard_games = 0
    total_db_games = 0
    total_db_box_scores = 0

    mismatched_dates = []
    missing_games = []
    missing_box_scores = []

    try:
        current = start
        day_num = 0

        while current <= end:
            day_num += 1
            games_data = fetch_games_for_date(session, current)
            n_scoreboard = len(games_data)
            total_scoreboard_games += n_scoreboard

            db_games = (
                session.query(Game)
                .filter(Game.game_date == current, Game.status == "final")
                .all()
            )
            n_db = len(db_games)
            total_db_games += n_db

            if n_scoreboard != n_db:
                mismatched_dates.append({
                    "date": current.isoformat(),
                    "scoreboard_games": n_scoreboard,
                    "db_games": n_db,
                })

            for g_data in games_data:
                gid = g_data["GAME_ID"]
                db_g = session.get(Game, gid)
                if not db_g or db_g.status != "final":
                    missing_games.append(gid)

                bs_count = session.query(TeamBoxScore).filter(TeamBoxScore.game_id == gid).count()
                total_db_box_scores += bs_count
                if bs_count < 2:
                    missing_box_scores.append({"game_id": gid, "bs_count": bs_count})

            if day_num % 50 == 0 or current == end:
                logger.info(
                    "audit_progress",
                    progress=f"{day_num}/{total_dates}",
                    date=current.isoformat(),
                    total_scoreboard_games=total_scoreboard_games,
                    total_db_games=total_db_games,
                )

            current += datetime.timedelta(days=1)

    finally:
        session.close()

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "total_dates": total_dates,
        "total_scoreboard_games": total_scoreboard_games,
        "total_db_games": total_db_games,
        "mismatched_dates": mismatched_dates,
        "missing_games": missing_games,
        "missing_box_scores": missing_box_scores,
    }


def main():
    if len(sys.argv) >= 3:
        start = datetime.date.fromisoformat(sys.argv[1])
        end = datetime.date.fromisoformat(sys.argv[2])
    elif len(sys.argv) == 2:
        start = datetime.date.fromisoformat(sys.argv[1])
        end = datetime.date.today() - datetime.timedelta(days=1)
    else:
        start = DEFAULT_START
        end = datetime.date.today() - datetime.timedelta(days=1)

    print(f"Starting audit for {start} to {end}...")
    res = audit_backfill(start, end)
    print("\n--- Audit Summary ---")
    print(f"Date Range: {res['start']} to {res['end']} ({res['total_dates']} days)")
    print(f"Total Scoreboard Games: {res['total_scoreboard_games']}")
    print(f"Total DB Games: {res['total_db_games']}")
    print(f"Mismatched Dates Count: {len(res['mismatched_dates'])}")
    if res["mismatched_dates"]:
        print("Mismatched Dates Sample (up to 10):", res["mismatched_dates"][:10])
    print(f"Missing Games Count: {len(res['missing_games'])}")
    if res["missing_games"]:
        print("Missing Games Sample:", res["missing_games"][:10])
    print(f"Missing Box Scores Count: {len(res['missing_box_scores'])}")
    if res["missing_box_scores"]:
        print("Missing Box Scores Sample:", res["missing_box_scores"][:10])


if __name__ == "__main__":
    main()
