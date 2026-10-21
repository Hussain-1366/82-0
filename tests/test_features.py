"""Integration tests for feature building, focusing on PostgreSQL upsert logic."""

import datetime
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from src.features.builder import compute_and_upsert_features
from src.models.game import Game
from src.models.team import Team
from src.models.team_game_feature import TeamGameFeature
from src.models.box_score import TeamBoxScore
from src.models.rating_history import RatingHistory


import os

# NOTE: These tests exercise ON CONFLICT DO UPDATE which requires PostgreSQL.
# Running against SQLite will fail. Ensure TEST_DATABASE_URL points to Postgres.
is_sqlite = os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:").startswith("sqlite")

@pytest.mark.skipif(is_sqlite, reason="Requires PostgreSQL for ON CONFLICT DO UPDATE")
def test_compute_and_upsert_features_new(db_session: Session, sample_game: Game):
    """Test inserting a new feature row for a scheduled game (NULL labels)."""
    # The game is scheduled, no box scores yet.
    # Change status for this test
    sample_game.status = "scheduled"
    sample_game.home_score = None
    sample_game.away_score = None
    db_session.commit()

    compute_and_upsert_features(
        db_session,
        sample_game,
        team_id=1,
        opponent_id=2,
        is_home=True
    )
    db_session.commit()

    feature = db_session.get(TeamGameFeature, (sample_game.game_id, 1))
    assert feature is not None
    assert feature.won is None
    assert feature.point_diff is None
    assert feature.is_home is True
    # Without previous games, EWMAs should be None
    assert feature.ewma_efg_pct is None


@pytest.mark.skipif(is_sqlite, reason="Requires PostgreSQL for ON CONFLICT DO UPDATE")
def test_compute_and_upsert_features_idempotent(db_session: Session, sample_game: Game):
    """Test upsert behavior when running computation multiple times."""
    # First computation
    compute_and_upsert_features(
        db_session, sample_game, team_id=1, opponent_id=2, is_home=True
    )
    db_session.commit()
    
    feature1 = db_session.get(TeamGameFeature, (sample_game.game_id, 1))
    
    # Second computation (simulate re-running the pipeline)
    compute_and_upsert_features(
        db_session, sample_game, team_id=1, opponent_id=2, is_home=True
    )
    db_session.commit()

    feature2 = db_session.get(TeamGameFeature, (sample_game.game_id, 1))
    
    assert feature1.game_id == feature2.game_id
    assert feature1.team_id == feature2.team_id
