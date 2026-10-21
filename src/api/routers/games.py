"""Games router — list with filtering and detail endpoints."""

from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from src.database import get_db
from src.api.dependencies import date_range_params, pagination_params
from src.models.game import Game
from src.schemas.game import GameRead

router = APIRouter(prefix="/games", tags=["games"])


@router.get("", response_model=list[GameRead])
def list_games(
    pagination: dict = Depends(pagination_params),
    dates: dict = Depends(date_range_params),
    season: str | None = Query(None, description="Season filter, e.g. '2025-26'"),
    team_id: int | None = Query(None, description="Filter by team (home or away)"),
    db: Session = Depends(get_db),
) -> list[Game]:
    """Return a paginated, filterable list of games.

    Supports filtering by date range, season, and team (as either home
    or away participant).
    """
    query = db.query(Game).options(
        joinedload(Game.home_team),
        joinedload(Game.away_team),
    )

    if dates["date_from"]:
        query = query.filter(Game.game_date >= dates["date_from"])
    if dates["date_to"]:
        query = query.filter(Game.game_date <= dates["date_to"])
    if season:
        query = query.filter(Game.season == season)
    if team_id:
        query = query.filter(
            (Game.home_team_id == team_id) | (Game.away_team_id == team_id)
        )

    return (
        query.order_by(Game.game_date.desc())
        .offset(pagination["skip"])
        .limit(pagination["limit"])
        .all()
    )


@router.get("/{game_id}", response_model=GameRead)
def get_game(game_id: str, db: Session = Depends(get_db)) -> Game:
    """Return a single game with nested team data."""
    game = (
        db.query(Game)
        .options(joinedload(Game.home_team), joinedload(Game.away_team))
        .filter(Game.game_id == game_id)
        .first()
    )
    if not game:
        raise HTTPException(status_code=404, detail=f"Game {game_id} not found")
    return game
