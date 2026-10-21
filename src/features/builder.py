"""Feature builder — orchestrates DB pull → compute → upsert.

Ties together the pure-computation modules (``four_factors``,
``situational``) with the database layer. Provides the single entry
point used by both the daily pipeline (Step 3) and backfill scripts.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pandas as pd
import structlog
from sqlalchemy import and_, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from src.features.four_factors import compute_current_ewma, compute_ewma_series
from src.features.situational import compute_rest_days
from src.models.box_score import TeamBoxScore
from src.models.game import Game
from src.models.rating_history import RatingHistory
from src.models.team_game_feature import TeamGameFeature

logger = structlog.get_logger()


def _pull_box_scores(
    session: Session,
    team_id: int,
    as_of_date: datetime.date,
) -> pd.DataFrame:
    """Pull a team's historical box scores with opponent DREB.

    Uses a self-join on ``team_box_scores`` to get the opponent's DREB
    for the same game (Option A from the implementation plan — single
    query, data complete on arrival).

    The ``WHERE g.game_date < :as_of_date`` clause is the lookahead guard.
    """
    query = (
        session.query(
            Game.game_id,
            Game.game_date,
            TeamBoxScore.fgm,
            TeamBoxScore.fga,
            TeamBoxScore.fg3m,
            TeamBoxScore.ftm,
            TeamBoxScore.fta,
            TeamBoxScore.oreb,
            TeamBoxScore.dreb,
            TeamBoxScore.tov,
        )
        .join(Game, Game.game_id == TeamBoxScore.game_id)
        .filter(
            TeamBoxScore.team_id == team_id,
            Game.game_date < as_of_date,  # ← THE LOOKAHEAD GUARD
            Game.status == "final",
        )
        .order_by(Game.game_date.asc())
    )

    rows = query.all()
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows, columns=[
        "game_id", "game_date", "fgm", "fga", "fg3m",
        "ftm", "fta", "oreb", "dreb", "tov",
    ])

    # Self-join to get opponent's DREB for ORB% calculation
    opp_dreb_query = (
        session.query(
            TeamBoxScore.game_id,
            TeamBoxScore.dreb.label("opp_dreb"),
        )
        .filter(TeamBoxScore.team_id != team_id)
        # Only for games this team played in
        .filter(
            TeamBoxScore.game_id.in_(df["game_id"].tolist())
        )
    )
    opp_df = pd.DataFrame(opp_dreb_query.all(), columns=["game_id", "opp_dreb"])
    df = df.merge(opp_df, on="game_id", how="left")

    return df


def _pull_all_box_scores(
    session: Session,
    team_id: int,
) -> pd.DataFrame:
    """Pull ALL final box scores for a team (no date filter).

    Used by the bulk backfill path. Returns the same schema as
    ``_pull_box_scores`` but without the ``game_date <`` guard,
    since the vectorized EWMA computation handles temporal ordering
    via ``.shift(1)`` internally.
    """
    query = (
        session.query(
            Game.game_id,
            Game.game_date,
            TeamBoxScore.fgm,
            TeamBoxScore.fga,
            TeamBoxScore.fg3m,
            TeamBoxScore.ftm,
            TeamBoxScore.fta,
            TeamBoxScore.oreb,
            TeamBoxScore.dreb,
            TeamBoxScore.tov,
        )
        .join(Game, Game.game_id == TeamBoxScore.game_id)
        .filter(
            TeamBoxScore.team_id == team_id,
            Game.status == "final",
        )
        .order_by(Game.game_date.asc(), Game.game_id.asc())
    )

    rows = query.all()
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows, columns=[
        "game_id", "game_date", "fgm", "fga", "fg3m",
        "ftm", "fta", "oreb", "dreb", "tov",
    ])

    # Self-join to get opponent's DREB for ORB% calculation
    opp_dreb_query = (
        session.query(
            TeamBoxScore.game_id,
            TeamBoxScore.dreb.label("opp_dreb"),
        )
        .filter(TeamBoxScore.team_id != team_id)
        .filter(
            TeamBoxScore.game_id.in_(df["game_id"].tolist())
        )
    )
    opp_df = pd.DataFrame(opp_dreb_query.all(), columns=["game_id", "opp_dreb"])
    df = df.merge(opp_df, on="game_id", how="left")

    return df


def _get_previous_game_date(
    session: Session,
    team_id: int,
    before_date: datetime.date,
) -> datetime.date | None:
    """Get the date of a team's most recent game before a given date."""
    result = (
        session.query(Game.game_date)
        .filter(
            Game.status == "final",
            Game.game_date < before_date,
            (Game.home_team_id == team_id) | (Game.away_team_id == team_id),
        )
        .order_by(Game.game_date.desc())
        .first()
    )
    return result[0] if result else None


def _get_rating_as_of(
    session: Session,
    team_id: int,
    as_of_date: datetime.date,
) -> dict[str, Decimal]:
    """Get a team's Glicko-2 rating as it stood before a given date.

    Queries ``rating_history`` with the strict date boundary.
    """
    from src.ratings.glicko2 import DEFAULT_RD, DEFAULT_RATING, DEFAULT_VOL

    latest = (
        session.query(RatingHistory)
        .filter(
            RatingHistory.team_id == team_id,
            RatingHistory.game_date < as_of_date,
        )
        .order_by(RatingHistory.game_date.desc())
        .first()
    )

    if latest:
        return {"rating": latest.rating, "rd": latest.rd}
    else:
        return {
            "rating": Decimal(str(DEFAULT_RATING)),
            "rd": Decimal(str(DEFAULT_RD)),
        }


def compute_and_upsert_features(
    session: Session,
    game: Game,
    team_id: int,
    opponent_id: int,
    is_home: bool,
) -> None:
    """Compute all features for one team in one game and upsert.

    This is the single entry point for feature computation. It:
    1. Pulls historical box scores (with lookahead guard)
    2. Computes EWMA Four Factors via Pandas
    3. Computes situational features (rest days, B2B)
    4. Looks up pre-game Glicko ratings
    5. Upserts into team_game_features

    Args:
        session: Active DB session.
        game: The game to compute features for.
        team_id: The team's ID.
        opponent_id: The opponent's ID.
        is_home: Whether this team is the home team.
    """
    as_of_date = game.game_date

    # EWMA Four Factors
    box_df = _pull_box_scores(session, team_id, as_of_date)
    team_ewma = compute_current_ewma(box_df)

    opp_box_df = _pull_box_scores(session, opponent_id, as_of_date)
    opp_ewma = compute_current_ewma(opp_box_df)

    # Situational
    prev_date = _get_previous_game_date(session, team_id, as_of_date)
    opp_prev_date = _get_previous_game_date(session, opponent_id, as_of_date)
    rest = compute_rest_days(as_of_date, prev_date)
    opp_rest = compute_rest_days(as_of_date, opp_prev_date)

    # Ratings
    team_rating = _get_rating_as_of(session, team_id, as_of_date)
    opp_rating = _get_rating_as_of(session, opponent_id, as_of_date)

    # Build the row
    row = {
        "game_id": game.game_id,
        "team_id": team_id,
        "opponent_id": opponent_id,
        "game_date": as_of_date,
        "is_home": is_home,
        "glicko_rating": team_rating["rating"],
        "glicko_rd": team_rating["rd"],
        "opp_glicko_rating": opp_rating["rating"],
        "opp_glicko_rd": opp_rating["rd"],
        "ewma_efg_pct": team_ewma["ewma_efg_pct"],
        "ewma_tov_pct": team_ewma["ewma_tov_pct"],
        "ewma_oreb_pct": team_ewma["ewma_oreb_pct"],
        "ewma_ftr": team_ewma["ewma_ftr"],
        "opp_ewma_efg_pct": opp_ewma["ewma_efg_pct"],
        "opp_ewma_tov_pct": opp_ewma["ewma_tov_pct"],
        "opp_ewma_oreb_pct": opp_ewma["ewma_oreb_pct"],
        "opp_ewma_ftr": opp_ewma["ewma_ftr"],
        "rest_days": rest["rest_days"],
        "is_back_to_back": rest["is_back_to_back"],
        "opp_rest_days": opp_rest["rest_days"],
        "opp_is_back_to_back": opp_rest["is_back_to_back"],
        # Labels are NULL — filled by Step 2.5 after game completes
        "won": None,
        "point_diff": None,
    }

    # Upsert: ON CONFLICT (game_id, team_id) DO UPDATE
    stmt = pg_insert(TeamGameFeature).values(**row)
    stmt = stmt.on_conflict_do_update(
        index_elements=["game_id", "team_id"],
        set_={
            k: v for k, v in row.items()
            if k not in ("game_id", "team_id", "won", "point_diff")
        },
    )
    session.execute(stmt)

    logger.debug(
        "feature_upserted",
        game_id=game.game_id,
        team_id=team_id,
        is_home=is_home,
    )


def bulk_compute_and_upsert_features(
    session: Session,
    team_id: int,
) -> int:
    """Vectorized backfill: compute EWMA features for ALL of a team's games at once.

    Replaces the O(N²) per-game loop used by ``run_backfill.py``.
    Pulls box scores once, calls ``compute_ewma_series`` once, then
    upserts one feature row per game.

    Ratings and situational features (rest days, B2B) are still looked
    up per-game since they depend on cross-team data.  The EWMA bulk
    computation is the dominant cost saving.

    Args:
        session: Active DB session.
        team_id: The team to backfill features for.

    Returns:
        Number of feature rows upserted.
    """
    # --- Bulk EWMA: one pull, one compute ---
    box_df = _pull_all_box_scores(session, team_id)
    ewma_df = compute_ewma_series(box_df)

    if ewma_df.empty:
        return 0

    # Index EWMA results by game_id for O(1) lookup
    ewma_by_game = ewma_df.set_index("game_id").to_dict("index")

    # Get all games this team played
    all_games = (
        session.query(Game)
        .filter(
            Game.status == "final",
            (Game.home_team_id == team_id) | (Game.away_team_id == team_id),
        )
        .order_by(Game.game_date.asc(), Game.game_id.asc())
        .all()
    )

    count = 0
    for game in all_games:
        is_home = game.home_team_id == team_id
        opponent_id = game.away_team_id if is_home else game.home_team_id
        as_of_date = game.game_date

        # EWMA from the pre-computed series
        game_ewma = ewma_by_game.get(game.game_id, {})
        team_ewma = {
            "ewma_efg_pct": None if pd.isna(game_ewma.get("ewma_efg_pct")) else game_ewma.get("ewma_efg_pct"),
            "ewma_tov_pct": None if pd.isna(game_ewma.get("ewma_tov_pct")) else game_ewma.get("ewma_tov_pct"),
            "ewma_oreb_pct": None if pd.isna(game_ewma.get("ewma_oreb_pct")) else game_ewma.get("ewma_oreb_pct"),
            "ewma_ftr": None if pd.isna(game_ewma.get("ewma_ftr")) else game_ewma.get("ewma_ftr"),
        }

        # Opponent EWMA: still per-game for correctness (opponent's
        # full history is a different team's data). This is acceptable
        # because the caller iterates per-team, so each team's own
        # EWMA is bulk-computed; the opponent lookup is a dict hit
        # when that opponent's bulk pass has already run.
        # For now, fall back to compute_current_ewma for opponents.
        opp_box_df = _pull_box_scores(session, opponent_id, as_of_date)
        opp_ewma = compute_current_ewma(opp_box_df)

        # Situational
        prev_date = _get_previous_game_date(session, team_id, as_of_date)
        opp_prev_date = _get_previous_game_date(session, opponent_id, as_of_date)
        rest = compute_rest_days(as_of_date, prev_date)
        opp_rest = compute_rest_days(as_of_date, opp_prev_date)

        # Ratings
        team_rating = _get_rating_as_of(session, team_id, as_of_date)
        opp_rating = _get_rating_as_of(session, opponent_id, as_of_date)

        row = {
            "game_id": game.game_id,
            "team_id": team_id,
            "opponent_id": opponent_id,
            "game_date": as_of_date,
            "is_home": is_home,
            "glicko_rating": team_rating["rating"],
            "glicko_rd": team_rating["rd"],
            "opp_glicko_rating": opp_rating["rating"],
            "opp_glicko_rd": opp_rating["rd"],
            "ewma_efg_pct": team_ewma["ewma_efg_pct"],
            "ewma_tov_pct": team_ewma["ewma_tov_pct"],
            "ewma_oreb_pct": team_ewma["ewma_oreb_pct"],
            "ewma_ftr": team_ewma["ewma_ftr"],
            "opp_ewma_efg_pct": opp_ewma["ewma_efg_pct"],
            "opp_ewma_tov_pct": opp_ewma["ewma_tov_pct"],
            "opp_ewma_oreb_pct": opp_ewma["ewma_oreb_pct"],
            "opp_ewma_ftr": opp_ewma["ewma_ftr"],
            "rest_days": rest["rest_days"],
            "is_back_to_back": rest["is_back_to_back"],
            "opp_rest_days": opp_rest["rest_days"],
            "opp_is_back_to_back": opp_rest["is_back_to_back"],
            "won": None,
            "point_diff": None,
        }

        stmt = pg_insert(TeamGameFeature).values(**row)
        stmt = stmt.on_conflict_do_update(
            index_elements=["game_id", "team_id"],
            set_={
                k: v for k, v in row.items()
                if k not in ("game_id", "team_id", "won", "point_diff")
            },
        )
        session.execute(stmt)
        count += 1

    logger.info(
        "bulk_features_upserted",
        team_id=team_id,
        rows=count,
    )
    return count
