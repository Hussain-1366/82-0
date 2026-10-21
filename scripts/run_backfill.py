"""Backfill script — historical data ingestion and feature computation.

Run after seeding teams and loading Kaggle CSVs:
    python -m scripts.run_backfill

Processes all historical games in strict chronological order:
1. Update Glicko-2 ratings for each game
2. Compute pre-game features for each team (vectorized bulk path)
3. Backfill outcome labels

This matches the behavior of the live daily pipeline, ensuring no
lookahead bias in the historical feature store.
"""

from __future__ import annotations

import structlog

from src.database import SessionLocal
from src.features.builder import bulk_compute_and_upsert_features
from src.labels.label_writer import backfill_labels_for_game
from src.models.game import Game
from src.models.team import Team
from src.ratings.engine import process_completed_games, reset_cache

logger = structlog.get_logger()


def run_backfill() -> None:
    """Run full historical backfill: ratings → features → labels."""
    session = SessionLocal()

    try:
        # Step 1: Process all ratings in chronological order
        logger.info("backfill_ratings_start")
        reset_cache()  # ensure clean state
        games_rated = process_completed_games(session)
        logger.info("backfill_ratings_complete", games=games_rated)

        # Step 2: Compute features for all teams (vectorized bulk path)
        # Instead of iterating per-game and re-pulling full history each
        # time (O(N²) per team), we pull each team's box scores ONCE and
        # compute EWMA for all their games in a single vectorized pass.
        logger.info("backfill_features_start")
        all_teams = session.query(Team).all()
        total_features = 0

        for team in all_teams:
            count = bulk_compute_and_upsert_features(session, team.team_id)
            total_features += count

            if total_features % 500 == 0:
                session.commit()
                logger.info("backfill_progress", features_upserted=total_features)

        session.commit()
        logger.info("backfill_features_complete", total_features=total_features)

        # Step 2.5: Backfill labels for all completed games
        logger.info("backfill_labels_start")
        all_games = (
            session.query(Game)
            .filter(Game.status == "final")
            .order_by(Game.game_date.asc(), Game.game_id.asc())
            .all()
        )

        for game in all_games:
            backfill_labels_for_game(session, game)

        session.commit()
        logger.info("backfill_complete", total_games=len(all_games), total_features=total_features)

    except Exception:
        session.rollback()
        logger.exception("backfill_failed")
        raise
    finally:
        session.close()


if __name__ == "__main__":
    run_backfill()
