"""Situational feature computation — rest days and back-to-back detection.

Pure logic module with no DB dependency. Takes a team's game schedule
(list of dates) and computes rest/travel features for each game.
"""

from __future__ import annotations

import datetime


def compute_rest_days(
    game_date: datetime.date,
    previous_game_date: datetime.date | None,
) -> dict[str, int | bool | None]:
    """Compute rest days and back-to-back status for a team.

    Args:
        game_date: Date of the current game.
        previous_game_date: Date of the team's most recent prior game,
                            or None if this is their first game.

    Returns:
        Dict with ``rest_days`` (int or None) and ``is_back_to_back`` (bool or None).
    """
    if previous_game_date is None:
        return {"rest_days": None, "is_back_to_back": None}

    days_off = (game_date - previous_game_date).days - 1  # subtract game day itself
    return {
        "rest_days": max(days_off, 0),
        "is_back_to_back": days_off == 0,
    }
