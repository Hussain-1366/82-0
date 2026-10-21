"""Shared test fixtures for the 82-0 test suite.

Provides a test database session that rolls back after each test,
sample team/game data factories, and a FastAPI TestClient.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.models import Base
from src.models.team import Team
from src.models.game import Game
from src.models.box_score import TeamBoxScore


# --- Test DB session (uses SQLite in-memory for speed) ---
# Note: for tests that exercise Postgres-specific features (ON CONFLICT),
# use a real Postgres test DB via TEST_DATABASE_URL env var.
# We map JSONB to JSON here so SQLite can at least create the tables.

TEST_DATABASE_URL = "sqlite:///:memory:"

from sqlalchemy.ext.compiler import compiles
from sqlalchemy.dialects.postgresql import JSONB

@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest.fixture
def db_session():
    """Yield a clean DB session that rolls back after the test."""
    engine = create_engine(TEST_DATABASE_URL)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()

    yield session

    session.rollback()
    session.close()
    Base.metadata.drop_all(engine)


# --- Sample data factories ---

@pytest.fixture
def sample_teams(db_session: Session) -> list[Team]:
    """Insert two sample teams and return them."""
    teams = [
        Team(team_id=1, abbreviation="HOM", full_name="Home Team", conference="East", division="Atlantic"),
        Team(team_id=2, abbreviation="AWY", full_name="Away Team", conference="West", division="Pacific"),
    ]
    db_session.add_all(teams)
    db_session.commit()
    return teams


@pytest.fixture
def sample_game(db_session: Session, sample_teams: list[Team]) -> Game:
    """Insert a sample completed game and return it."""
    game = Game(
        game_id="0022400001",
        game_date=datetime.date(2025, 10, 22),
        season="2025-26",
        season_type="Regular Season",
        home_team_id=1,
        away_team_id=2,
        home_score=110,
        away_score=105,
        status="final",
    )
    db_session.add(game)
    db_session.commit()
    return game


@pytest.fixture
def sample_box_scores(db_session: Session, sample_game: Game) -> list[TeamBoxScore]:
    """Insert sample box scores for both teams in the sample game."""
    box_scores = [
        TeamBoxScore(
            game_id="0022400001", team_id=1,
            fgm=40, fga=88, fg3m=12, fg3a=30,
            ftm=18, fta=22, oreb=10, dreb=35,
            ast=25, stl=8, blk=5, tov=12, pf=20, pts=110,
        ),
        TeamBoxScore(
            game_id="0022400001", team_id=2,
            fgm=38, fga=85, fg3m=10, fg3a=28,
            ftm=19, fta=24, oreb=8, dreb=33,
            ast=22, stl=6, blk=4, tov=14, pf=18, pts=105,
        ),
    ]
    db_session.add_all(box_scores)
    db_session.commit()
    return box_scores
