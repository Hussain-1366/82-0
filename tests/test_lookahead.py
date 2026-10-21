"""Integration tests to ensure strict lookahead bias prevention."""

import datetime

import pytest
from sqlalchemy.orm import Session

from src.features.builder import _pull_box_scores, _get_rating_as_of
from src.models.game import Game
from src.models.box_score import TeamBoxScore
from src.models.rating_history import RatingHistory


def test_pull_box_scores_strictly_before_as_of_date(db_session: Session, sample_game: Game, sample_box_scores: list[TeamBoxScore]):
    """Verify that box scores are only pulled from games strictly BEFORE the target date."""
    team_id = 1
    
    # If as_of_date is exactly the game date, the game should NOT be included
    df = _pull_box_scores(db_session, team_id, sample_game.game_date)
    assert df.empty

    # If as_of_date is the day after the game, the game SHOULD be included
    day_after = sample_game.game_date + datetime.timedelta(days=1)
    df_after = _pull_box_scores(db_session, team_id, day_after)
    assert not df_after.empty
    assert len(df_after) == 1
    assert df_after.iloc[0]["game_id"] == sample_game.game_id


def test_get_rating_strictly_before_as_of_date(db_session: Session):
    """Verify that we only fetch ratings snapshot from strictly BEFORE the target date."""
    team_id = 1
    game_date = datetime.date(2025, 10, 22)
    
    # Insert a rating history row exactly on the game date (this happens just before the game)
    history = RatingHistory(
        id=1,
        team_id=team_id,
        as_of_game_id="0022400001",
        game_date=game_date,
        rating=1550.0,
        rd=300.0,
        vol=0.06
    )
    db_session.add(history)
    db_session.commit()

    # Querying exactly on game_date should MISS the rating just inserted for that date
    # (because it enforces strict less-than `<` to ensure we don't accidentally pull post-game rating)
    rating_exact = _get_rating_as_of(db_session, team_id, game_date)
    assert rating_exact["rating"] == 1500.0  # Default fallback

    # Querying the day after should HIT the rating
    day_after = game_date + datetime.timedelta(days=1)
    rating_after = _get_rating_as_of(db_session, team_id, day_after)
    assert rating_after["rating"] == 1550.0
