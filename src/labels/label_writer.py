"""Label writer — backfills won/point_diff on existing feature rows.

Step 2.5 of the daily pipeline: for each game that was just marked final,
UPDATE the two existing ``team_game_features`` rows (one per team) with
the outcome labels (``won``, ``point_diff``).

This is separate from feature *computation* (Step 3) because the feature
rows were created *before* the game was played (with labels as NULL).
Once the game is final, we write the labels without touching the
pre-game features — preserving the temporal integrity of the row.
"""

from __future__ import annotations

import structlog
from sqlalchemy.orm import Session

from src.models.game import Game
from src.models.team_game_feature import TeamGameFeature

logger = structlog.get_logger()


def backfill_labels_for_game(session: Session, game: Game) -> int:
    """Write outcome labels onto feature rows for a single finalized game.

    Args:
        session: Active DB session (caller manages transaction).
        game: A game with ``status='final'`` and scores populated.

    Returns:
        Number of feature rows updated (0, 1, or 2).
    """
    if game.status != "final":
        return 0

    if game.home_score is None or game.away_score is None:
        logger.warning(
            "final_game_missing_scores",
            game_id=game.game_id,
        )
        return 0

    home_won = game.home_score > game.away_score
    point_diff_home = game.home_score - game.away_score

    updated = 0

    # Home team's feature row
    home_row = session.get(TeamGameFeature, (game.game_id, game.home_team_id))
    if home_row and home_row.won is None:
        home_row.won = home_won
        home_row.point_diff = point_diff_home
        updated += 1

    # Away team's feature row
    away_row = session.get(TeamGameFeature, (game.game_id, game.away_team_id))
    if away_row and away_row.won is None:
        away_row.won = not home_won
        away_row.point_diff = -point_diff_home
        updated += 1

    if updated:
        logger.info(
            "labels_backfilled",
            game_id=game.game_id,
            rows_updated=updated,
            home_won=home_won,
            point_diff=point_diff_home,
        )

    return updated


def backfill_all_pending_labels(session: Session) -> int:
    """Find all final games with unlabeled feature rows and fill them in.

    Idempotent: rows that already have labels (``won IS NOT NULL``) are
    skipped by the individual row check in ``backfill_labels_for_game``.

    Returns:
        Total number of feature rows updated.
    """
    # Find final games where at least one feature row has NULL labels
    games_needing_labels = (
        session.query(Game)
        .join(
            TeamGameFeature,
            TeamGameFeature.game_id == Game.game_id,
        )
        .filter(
            Game.status == "final",
            TeamGameFeature.won.is_(None),
        )
        .distinct()
        .all()
    )

    total = 0
    for game in games_needing_labels:
        total += backfill_labels_for_game(session, game)

    if total:
        session.commit()
        logger.info("label_backfill_complete", rows_updated=total)

    return total
