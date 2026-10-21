"""Bulk load Kaggle data for historical seasons.

Usage:
    python -m scripts.load_kaggle_data
"""

from __future__ import annotations

import structlog
from pathlib import Path

from src.database import SessionLocal
from src.ingestion.kaggle_loader import load_games_csv, load_box_scores_csv
from src.ratings.engine import reset_cache, process_completed_games
from src.features.builder import bulk_compute_and_upsert_features
from src.models.team import Team
from src.labels.label_writer import backfill_labels_for_game
from src.models.game import Game

logger = structlog.get_logger()

def load_all():
    data_dir = Path("data")
    games_csv = data_dir / "games.csv"
    
    # Kaggle dumps sometimes name this games_details.csv or team_box_scores.csv
    details_csv = data_dir / "games_details.csv"
    if not details_csv.exists():
        details_csv = data_dir / "team_box_scores.csv"

    if not games_csv.exists() or not details_csv.exists():
        logger.error("missing_kaggle_csvs", games=games_csv.exists(), details=details_csv.exists())
        raise FileNotFoundError(f"Ensure {games_csv} and {details_csv} exist in the data/ directory.")

    session = SessionLocal()
    try:
        logger.info("bulk_load_start")
        load_games_csv(session, games_csv)
        load_box_scores_csv(session, details_csv)
        logger.info("bulk_load_complete")
        
        # After loading raw Kaggle data, we must backfill ratings and features
        # so that the loaded data becomes training-ready rows.
        logger.info("backfill_ratings_start")
        reset_cache()
        games_rated = process_completed_games(session)
        logger.info("backfill_ratings_complete", games=games_rated)
        
        logger.info("backfill_features_start")
        all_teams = session.query(Team).all()
        total_features = 0
        for team in all_teams:
            count = bulk_compute_and_upsert_features(session, team.team_id)
            total_features += count
            if total_features % 500 == 0:
                session.commit()
                
        session.commit()
        logger.info("backfill_features_complete", total_features=total_features)
        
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
        logger.info("backfill_labels_complete", total_games=len(all_games))
        
    except Exception as e:
        session.rollback()
        logger.exception("bulk_load_failed")
        raise e
    finally:
        session.close()

if __name__ == "__main__":
    load_all()
