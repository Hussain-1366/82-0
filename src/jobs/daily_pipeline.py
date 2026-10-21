"""Daily pipeline — the 4-step sequential job.

Runs once nightly via APScheduler (in-process). Each step is idempotent
and safe to re-run without corrupting state.

Steps:
  1. Ingest yesterday's completed games + box scores from nba_api
  2. Update Glicko-2 ratings for newly-completed games
  2.5. Backfill labels (won/point_diff) on feature rows for finalized games
  3. Compute features for upcoming games

Can also be run manually:
    python -m src.jobs.daily_pipeline
"""

from __future__ import annotations

import datetime

import structlog

from src.database import SessionLocal
from src.features.builder import compute_and_upsert_features
from src.ingestion.game_fetcher import (
    fetch_box_score_for_game,
    fetch_games_for_date,
    upsert_box_score,
    upsert_game,
)
from src.labels.label_writer import backfill_all_pending_labels
from src.models.game import Game
from src.ratings.engine import process_completed_games

logger = structlog.get_logger()


def run_pipeline(target_date: datetime.date | None = None) -> dict:
    """Execute the full daily pipeline.

    Args:
        target_date: Date to ingest games for. Defaults to yesterday.

    Returns:
        Summary dict with counts from each step.
    """
    if target_date is None:
        target_date = datetime.date.today() - datetime.timedelta(days=1)

    logger.info("pipeline_start", target_date=target_date.isoformat())
    summary: dict[str, int] = {}

    session = SessionLocal()
    try:
        # --- Step 1: Ingest ---
        logger.info("step_1_ingest", date=target_date.isoformat())
        games_data = fetch_games_for_date(session, target_date)
        for game_data in games_data:
            upsert_game(session, game_data)
            # Fetch and upsert team box scores via BoxScoreTraditionalV3
            game_id = game_data["GAME_ID"]
            box_scores = fetch_box_score_for_game(session, game_id)
            for bs in box_scores:
                upsert_box_score(session, game_id, bs["TEAM_ID"], bs)
        session.commit()
        summary["games_ingested"] = len(games_data)

        # --- Step 2: Update ratings ---
        logger.info("step_2_ratings")
        games_rated = process_completed_games(session)
        summary["games_rated"] = games_rated

        # --- Step 2.5: Backfill labels ---
        logger.info("step_2_5_labels")
        labels_filled = backfill_all_pending_labels(session)
        summary["labels_filled"] = labels_filled

        # --- Step 3: Compute features for upcoming games ---
        logger.info("step_3_features")
        upcoming = (
            session.query(Game)
            .filter(
                Game.status == "scheduled",
                Game.game_date >= datetime.date.today(),
            )
            .order_by(Game.game_date.asc())
            .all()
        )

        features_computed = 0
        for game in upcoming:
            # Home team features
            compute_and_upsert_features(
                session, game,
                team_id=game.home_team_id,
                opponent_id=game.away_team_id,
                is_home=True,
            )
            # Away team features
            compute_and_upsert_features(
                session, game,
                team_id=game.away_team_id,
                opponent_id=game.home_team_id,
                is_home=False,
            )
            features_computed += 1

        session.commit()
        summary["features_computed"] = features_computed

        logger.info("pipeline_complete", **summary)
        return summary

    except Exception:
        session.rollback()
        logger.exception("pipeline_failed")
        raise
    finally:
        session.close()


if __name__ == "__main__":
    import sys

    date = None
    if len(sys.argv) > 1:
        date = datetime.date.fromisoformat(sys.argv[1])

    run_pipeline(date)
