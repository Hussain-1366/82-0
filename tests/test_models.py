"""Unit tests for ORM models and relationships."""

import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from src.models.team import Team
from src.models.game import Game
from src.models.box_score import TeamBoxScore
from src.models.team_game_feature import TeamGameFeature
from src.models.rating_history import RatingHistory


def test_team_creation(db_session: Session):
    team = Team(
        team_id=1,
        abbreviation="BOS",
        full_name="Boston Celtics",
        conference="East",
        division="Atlantic"
    )
    db_session.add(team)
    db_session.commit()

    retrieved = db_session.get(Team, 1)
    assert retrieved is not None
    assert retrieved.abbreviation == "BOS"


def test_game_and_box_score_relationship(db_session: Session, sample_game: Game, sample_box_scores: list[TeamBoxScore]):
    retrieved_game = db_session.get(Game, sample_game.game_id)
    assert retrieved_game is not None
    assert retrieved_game.status == "final"
    assert len(retrieved_game.box_scores) == 2
    assert retrieved_game.box_scores[0].pts == 110


def test_feature_creation(db_session: Session, sample_game: Game):
    feature = TeamGameFeature(
        game_id=sample_game.game_id,
        team_id=1,
        opponent_id=2,
        game_date=sample_game.game_date,
        is_home=True,
        glicko_rating=Decimal("1500.00"),
        glicko_rd=Decimal("350.00"),
        opp_glicko_rating=Decimal("1500.00"),
        opp_glicko_rd=Decimal("350.00"),
        ewma_efg_pct=0.550,
        ewma_tov_pct=0.120,
        ewma_oreb_pct=0.250,
        ewma_ftr=0.200,
        opp_ewma_efg_pct=0.520,
        opp_ewma_tov_pct=0.140,
        opp_ewma_oreb_pct=0.280,
        opp_ewma_ftr=0.220,
        rest_days=1,
        is_back_to_back=False,
        opp_rest_days=2,
        opp_is_back_to_back=False,
        won=True,
        point_diff=5
    )
    db_session.add(feature)
    db_session.commit()

    retrieved = db_session.get(TeamGameFeature, (sample_game.game_id, 1))
    assert retrieved is not None
    assert retrieved.won is True
    assert retrieved.point_diff == 5
    assert retrieved.game_id == sample_game.game_id
