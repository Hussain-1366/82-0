"""Features router — feature snapshots and rating history."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from src.database import get_db
from src.models.rating_history import RatingHistory
from src.models.team import Team
from src.models.team_game_feature import TeamGameFeature
from src.schemas.feature import (
    FeatureRead,
    FourFactorsSnapshot,
    GlickoSnapshot,
)
from src.schemas.rating import RatingPoint, RatingTimeSeries
from src.schemas.team import TeamRead

router = APIRouter(tags=["features"])


@router.get("/features/{game_id}", response_model=list[FeatureRead])
def get_game_features(
    game_id: str,
    db: Session = Depends(get_db),
) -> list[dict]:
    """Return the feature snapshots for both teams in a game.

    Returns two objects (one per team) with nested Glicko and Four Factors
    sub-objects ready for the frontend to render as glassmorphism cards.
    """
    rows = (
        db.query(TeamGameFeature)
        .filter(TeamGameFeature.game_id == game_id)
        .all()
    )
    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"No features found for game {game_id}",
        )

    results = []
    for row in rows:
        results.append({
            "game_id": row.game_id,
            "team_id": row.team_id,
            "opponent_id": row.opponent_id,
            "game_date": row.game_date,
            "is_home": row.is_home,
            "glicko": GlickoSnapshot(rating=row.glicko_rating, rd=row.glicko_rd),
            "opponent_glicko": GlickoSnapshot(
                rating=row.opp_glicko_rating, rd=row.opp_glicko_rd
            ),
            "four_factors": FourFactorsSnapshot(
                ewma_efg_pct=row.ewma_efg_pct,
                ewma_tov_pct=row.ewma_tov_pct,
                ewma_oreb_pct=row.ewma_oreb_pct,
                ewma_ftr=row.ewma_ftr,
            ),
            "opponent_four_factors": FourFactorsSnapshot(
                ewma_efg_pct=row.opp_ewma_efg_pct,
                ewma_tov_pct=row.opp_ewma_tov_pct,
                ewma_oreb_pct=row.opp_ewma_oreb_pct,
                ewma_ftr=row.opp_ewma_ftr,
            ),
            "rest_days": row.rest_days,
            "is_back_to_back": row.is_back_to_back,
            "opp_rest_days": row.opp_rest_days,
            "opp_is_back_to_back": row.opp_is_back_to_back,
            "won": row.won,
            "point_diff": row.point_diff,
        })
    return results


@router.get("/ratings/{team_id}/history", response_model=RatingTimeSeries)
def get_rating_history(
    team_id: int,
    season: str | None = Query(None, description="Filter by season, e.g. '2025-26'"),
    db: Session = Depends(get_db),
) -> dict:
    """Return a team's Glicko-2 rating time series for charting.

    Optionally filter by season. Returns data ordered chronologically,
    ready for direct consumption by a line chart component.
    """
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail=f"Team {team_id} not found")

    query = (
        db.query(RatingHistory)
        .filter(RatingHistory.team_id == team_id)
        .order_by(RatingHistory.game_date.asc())
    )

    # If season filter is provided, join to games table to filter
    if season:
        from src.models.game import Game

        query = query.join(
            Game, RatingHistory.as_of_game_id == Game.game_id
        ).filter(Game.season == season)

    history = [
        RatingPoint(
            game_date=row.game_date,
            rating=row.rating,
            rd=row.rd,
        )
        for row in query.all()
    ]

    return {
        "team": TeamRead.model_validate(team),
        "history": history,
    }
