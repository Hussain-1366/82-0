"""Rating engine — orchestrates Glicko-2 updates across games.

Processes newly-completed games in chronological order, snapshots
pre-game ratings to ``rating_history``, and updates current ratings.
Idempotent: re-running for an already-processed game is a safe no-op.
"""

from __future__ import annotations

import structlog
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from src.models.game import Game
from src.models.rating_history import RatingHistory
from src.ratings.glicko2 import DEFAULT_RD, DEFAULT_RATING, DEFAULT_VOL, GlickoRating, update_rating

logger = structlog.get_logger()

# In-memory cache of current ratings, keyed by team_id.
# Populated on first access, updated as games are processed.
_current_ratings: dict[int, GlickoRating] = {}


def _get_current_rating(session: Session, team_id: int) -> GlickoRating:
    """Get or initialize a team's current Glicko-2 rating.

    First checks the in-memory cache, then falls back to the latest
    entry in ``rating_history``, then creates a default.
    """
    if team_id in _current_ratings:
        return _current_ratings[team_id]

    # Check rating_history for the latest snapshot
    latest = (
        session.query(RatingHistory)
        .filter(RatingHistory.team_id == team_id)
        .order_by(RatingHistory.game_date.desc())
        .first()
    )

    if latest:
        rating = GlickoRating(
            rating=float(latest.rating),
            rd=float(latest.rd),
            vol=float(latest.vol),
        )
    else:
        rating = GlickoRating()  # defaults

    _current_ratings[team_id] = rating
    return rating


def _is_game_processed(session: Session, game_id: str) -> bool:
    """Check if a game has already been processed for ratings.

    Uses the existence of rating_history rows as the idempotency guard.
    """
    return (
        session.query(RatingHistory)
        .filter(RatingHistory.as_of_game_id == game_id)
        .first()
        is not None
    )


def process_game(session: Session, game: Game) -> None:
    """Update Glicko-2 ratings for a single completed game.

    Idempotent: skips games that have already been processed.
    Snapshots the pre-game ratings before applying the update.

    Args:
        session: Active DB session (caller manages the transaction).
        game: A completed game (status='final') with scores populated.
    """
    if _is_game_processed(session, game.game_id):
        logger.debug("game_already_processed", game_id=game.game_id)
        return

    if game.home_score is None or game.away_score is None:
        logger.warning(
            "game_missing_scores_skipped",
            game_id=game.game_id,
            game_date=game.game_date,
        )
        return

    home_rating = _get_current_rating(session, game.home_team_id)
    away_rating = _get_current_rating(session, game.away_team_id)

    # Snapshot PRE-game ratings (this is what feature queries read)
    session.add(RatingHistory(
        team_id=game.home_team_id,
        as_of_game_id=game.game_id,
        game_date=game.game_date,
        rating=home_rating.rating,
        rd=home_rating.rd,
        vol=home_rating.vol,
    ))
    session.add(RatingHistory(
        team_id=game.away_team_id,
        as_of_game_id=game.game_id,
        game_date=game.game_date,
        rating=away_rating.rating,
        rd=away_rating.rd,
        vol=away_rating.vol,
    ))

    # Determine outcome
    home_won = game.home_score > game.away_score  # type: ignore[operator]
    home_score_val = 1.0 if home_won else 0.0

    # Update ratings
    new_home = update_rating(home_rating, [away_rating], [home_score_val])
    new_away = update_rating(away_rating, [home_rating], [1.0 - home_score_val])

    # Update in-memory cache
    _current_ratings[game.home_team_id] = new_home
    _current_ratings[game.away_team_id] = new_away

    logger.info(
        "ratings_updated",
        game_id=game.game_id,
        home_team=game.home_team_id,
        home_rating=f"{new_home.rating:.1f}",
        away_team=game.away_team_id,
        away_rating=f"{new_away.rating:.1f}",
    )


def process_completed_games(session: Session) -> int:
    """Process all completed games that haven't had ratings updated yet.

    Games are processed in strict chronological order to maintain the
    correct rating progression. Returns the count of games processed.
    """
    # Find all final games that don't have rating_history entries
    processed_game_ids = (
        session.query(RatingHistory.as_of_game_id).distinct().subquery()
    )
    unprocessed = (
        session.query(Game)
        .filter(
            Game.status == "final",
            ~Game.game_id.in_(select(processed_game_ids.c.as_of_game_id)),
        )
        .order_by(Game.game_date.asc(), Game.game_id.asc())
        .all()
    )

    for game in unprocessed:
        process_game(session, game)

    if unprocessed:
        session.commit()
        logger.info("rating_batch_complete", games_processed=len(unprocessed))

    return len(unprocessed)


def reset_cache() -> None:
    """Clear the in-memory rating cache. Useful for testing."""
    _current_ratings.clear()
