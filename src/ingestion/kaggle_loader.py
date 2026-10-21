"""Kaggle CSV loader — bulk historical backfill.

Loads games and team box scores from Kaggle CSV dumps into the database.
This is the primary path for seeding historical data (5+ seasons) —
much faster and more reliable than hitting nba_api for thousands of
rate-limited requests.

Expected CSV files (place in ``data/`` directory):
- ``games.csv``: game_id, game_date, season, home_team_id, away_team_id,
                  home_score, away_score
- ``games_details.csv`` or ``team_box_scores.csv``: game-level team stats

The exact column mapping depends on the Kaggle dataset used. The
``load_*`` functions handle common column name variations.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from src.models.box_score import TeamBoxScore
from src.models.game import Game

logger = structlog.get_logger()


def load_games_csv(session: Session, csv_path: str | Path) -> int:
    """Load games from a Kaggle CSV into the ``games`` table.

    Args:
        session: Active DB session.
        csv_path: Path to the games CSV file.

    Returns:
        Number of rows upserted.
    """
    df = pd.read_csv(csv_path)

    # Normalize column names to lowercase
    df.columns = df.columns.str.lower().str.strip()

    # Map common Kaggle column name variations
    col_map = {
        "game_date_est": "game_date",
        "home_team_id": "home_team_id",
        "visitor_team_id": "away_team_id",
        "pts_home": "home_score",
        "pts_away": "away_score",
    }
    df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})

    count = 0
    for _, row in df.iterrows():
        game_id = str(row.get("game_id", ""))
        if not game_id:
            continue

        stmt = pg_insert(Game).values(
            game_id=game_id,
            game_date=pd.to_datetime(row["game_date"]).date(),
            season=str(row.get("season", "")),
            season_type="Regular Season",  # Kaggle dumps are typically regular season
            home_team_id=int(row["home_team_id"]),
            away_team_id=int(row["away_team_id"]),
            home_score=int(row["home_score"]) if pd.notna(row.get("home_score")) else None,
            away_score=int(row["away_score"]) if pd.notna(row.get("away_score")) else None,
            status="final" if pd.notna(row.get("home_score")) else "scheduled",
        ).on_conflict_do_nothing(index_elements=["game_id"])
        session.execute(stmt)
        count += 1

    session.commit()
    logger.info("kaggle_games_loaded", path=str(csv_path), rows=count)
    return count


def load_box_scores_csv(session: Session, csv_path: str | Path) -> int:
    """Load team box scores from a Kaggle CSV.

    Handles aggregation from player-level detail CSVs if needed.

    Args:
        session: Active DB session.
        csv_path: Path to the box scores or game details CSV.

    Returns:
        Number of rows upserted.
    """
    df = pd.read_csv(csv_path)
    df.columns = df.columns.str.lower().str.strip()

    # If this is a player-level detail file, aggregate to team level
    if "player_id" in df.columns:
        logger.info("aggregating_player_stats", path=str(csv_path))
        agg_cols = {
            "fgm": "sum", "fga": "sum", "fg3m": "sum", "fg3a": "sum",
            "ftm": "sum", "fta": "sum", "oreb": "sum", "dreb": "sum",
            "ast": "sum", "stl": "sum", "blk": "sum",
            "pts": "sum", "pf": "sum",
        }
        # Handle TOV vs TO column naming
        tov_col = "tov" if "tov" in df.columns else "to" if "to" in df.columns else None
        if tov_col:
            agg_cols[tov_col] = "sum"

        available_cols = {k: v for k, v in agg_cols.items() if k in df.columns}
        df = df.groupby(["game_id", "team_id"], as_index=False).agg(available_cols)

        if tov_col and tov_col != "tov":
            df = df.rename(columns={tov_col: "tov"})

    count = 0
    for _, row in df.iterrows():
        game_id = str(row["game_id"])
        team_id = int(row["team_id"])

        stats = {
            "fgm": int(row["fgm"]) if pd.notna(row.get("fgm")) else None,
            "fga": int(row["fga"]) if pd.notna(row.get("fga")) else None,
            "fg3m": int(row["fg3m"]) if pd.notna(row.get("fg3m")) else None,
            "fg3a": int(row.get("fg3a")) if pd.notna(row.get("fg3a")) else None,
            "ftm": int(row["ftm"]) if pd.notna(row.get("ftm")) else None,
            "fta": int(row["fta"]) if pd.notna(row.get("fta")) else None,
            "oreb": int(row["oreb"]) if pd.notna(row.get("oreb")) else None,
            "dreb": int(row["dreb"]) if pd.notna(row.get("dreb")) else None,
            "ast": int(row.get("ast")) if pd.notna(row.get("ast")) else None,
            "stl": int(row.get("stl")) if pd.notna(row.get("stl")) else None,
            "blk": int(row.get("blk")) if pd.notna(row.get("blk")) else None,
            "tov": int(row.get("tov")) if pd.notna(row.get("tov")) else None,
            "pf": int(row.get("pf")) if pd.notna(row.get("pf")) else None,
            "pts": int(row["pts"]) if pd.notna(row.get("pts")) else None,
        }

        stmt = pg_insert(TeamBoxScore).values(
            game_id=game_id, team_id=team_id, **stats
        ).on_conflict_do_nothing(index_elements=["game_id", "team_id"])
        session.execute(stmt)
        count += 1

    session.commit()
    logger.info("kaggle_box_scores_loaded", path=str(csv_path), rows=count)
    return count
