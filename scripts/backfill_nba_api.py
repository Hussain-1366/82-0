"""Backfill historical games + box scores via nba_api.

Raw data ingestion only — does NOT run Glicko/EWMA/feature/label steps.
Run ``scripts/run_backfill.py`` separately after this completes.

Reuses the exact same functions from ``src.ingestion.game_fetcher``
that the daily pipeline calls (retry/backoff, ApiCache, rate limiter).

Usage:
    python -m scripts.backfill_nba_api                        # default: 2020-12-22 through yesterday
    python -m scripts.backfill_nba_api 2021-10-19 2021-10-25  # specific week
"""

from __future__ import annotations

import datetime
import sys
import time

import structlog

from src.database import SessionLocal
from src.ingestion.game_fetcher import (
    fetch_box_score_for_game,
    fetch_games_for_date,
    upsert_box_score,
    upsert_game,
)
from src.models.box_score import TeamBoxScore
from src.models.game import Game

logger = structlog.get_logger()

# Default range: 2020-21 season start through yesterday
DEFAULT_START = datetime.date(2020, 12, 22)


def _is_date_fully_ingested(session, target_date: datetime.date, games_data: list[dict]) -> bool:
    """Check if ALL games on the scoreboard for a date are present in DB with 2 box scores each.

    Prevents partial ingestion gaps: a date is ONLY skipped if every game returned
    by the scoreboard API exists in the DB with status='final' and exactly 2 box scores.
    """
    if not games_data:
        return True

    for game_data in games_data:
        game_id = game_data["GAME_ID"]
        # Check game in DB
        db_game = session.query(Game).filter(Game.game_id == game_id, Game.status == "final").first()
        if not db_game:
            return False

        # Check 2 box scores in DB
        bs_count = session.query(TeamBoxScore).filter(TeamBoxScore.game_id == game_id).count()
        if bs_count < 2:
            return False

    return True


def ingest_date(session, target_date: datetime.date, games_data: list[dict]) -> dict:
    """Ingest games + box scores for a single date.

    Returns:
        Dict with ``games_ingested`` and ``box_scores_ingested`` counts.
    """
    games_ingested = 0
    box_scores_ingested = 0

    for game_data in games_data:
        upsert_game(session, game_data)
        games_ingested += 1

        game_id = game_data["GAME_ID"]
        # Check if box scores already exist for this game to avoid unnecessary API calls
        existing_bs = session.query(TeamBoxScore).filter(TeamBoxScore.game_id == game_id).count()
        if existing_bs < 2:
            box_scores = fetch_box_score_for_game(session, game_id)
            for bs in box_scores:
                upsert_box_score(session, game_id, bs["TEAM_ID"], bs)
                box_scores_ingested += 1
        else:
            box_scores_ingested += 2

    session.commit()
    return {
        "games_ingested": games_ingested,
        "box_scores_ingested": box_scores_ingested,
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

    total_days = (end - start).days + 1
    logger.info(
        "backfill_start",
        start=start.isoformat(),
        end=end.isoformat(),
        total_days=total_days,
    )

    session = SessionLocal()
    total_games = 0
    total_box_scores = 0
    skipped_dates = 0
    failed_dates = []
    start_time = time.time()

    try:
        current = start
        day_num = 0

        while current <= end:
            day_num += 1

            try:
                # Fetch scoreboard (uses ApiCache if already fetched)
                games_data = fetch_games_for_date(session, current)

                # Strict check: skip only if ALL games on scoreboard have full box scores in DB
                if _is_date_fully_ingested(session, current, games_data):
                    logger.info(
                        "date_skipped",
                        date=current.isoformat(),
                        scoreboard_games=len(games_data),
                        progress=f"{day_num}/{total_days}",
                    )
                    skipped_dates += 1
                    current += datetime.timedelta(days=1)
                    continue

                result = ingest_date(session, current, games_data)
                games = result["games_ingested"]
                box = result["box_scores_ingested"]
                total_games += games
                total_box_scores += box

                elapsed = time.time() - start_time
                logger.info(
                    "date_complete",
                    date=current.isoformat(),
                    games=games,
                    box_scores=box,
                    progress=f"{day_num}/{total_days}",
                    elapsed_min=f"{elapsed / 60:.1f}",
                    total_games_so_far=total_games,
                )
            except Exception:
                logger.exception("date_failed", date=current.isoformat())
                failed_dates.append(current.isoformat())
                session.rollback()

            current += datetime.timedelta(days=1)

    finally:
        session.close()

    elapsed_total = time.time() - start_time
    logger.info(
        "backfill_complete",
        start=start.isoformat(),
        end=end.isoformat(),
        total_games=total_games,
        total_box_scores=total_box_scores,
        skipped_dates=skipped_dates,
        failed_dates=failed_dates,
        wall_clock_min=f"{elapsed_total / 60:.1f}",
    )


if __name__ == "__main__":
    main()
