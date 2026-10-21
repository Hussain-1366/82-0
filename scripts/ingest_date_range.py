"""Ingest a range of dates through the daily pipeline.

Usage:
    python -m scripts.ingest_date_range 2024-10-22 2024-11-15
"""

from __future__ import annotations

import datetime
import sys

import structlog

from src.jobs.daily_pipeline import run_pipeline

logger = structlog.get_logger()


def main():
    if len(sys.argv) < 3:
        print("Usage: python -m scripts.ingest_date_range START_DATE END_DATE")
        print("Example: python -m scripts.ingest_date_range 2024-10-22 2024-11-15")
        sys.exit(1)

    start = datetime.date.fromisoformat(sys.argv[1])
    end = datetime.date.fromisoformat(sys.argv[2])

    current = start
    total_games = 0
    total_box_scores = 0

    while current <= end:
        logger.info("ingesting_date", date=current.isoformat())
        try:
            summary = run_pipeline(current)
            total_games += summary.get("games_ingested", 0)
            logger.info(
                "date_complete",
                date=current.isoformat(),
                games=summary.get("games_ingested", 0),
                rated=summary.get("games_rated", 0),
            )
        except Exception:
            logger.exception("date_failed", date=current.isoformat())

        current += datetime.timedelta(days=1)

    logger.info(
        "range_complete",
        start=start.isoformat(),
        end=end.isoformat(),
        total_games=total_games,
    )


if __name__ == "__main__":
    main()
