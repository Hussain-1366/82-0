"""Teams router — list and detail endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from src.database import get_db
from src.api.dependencies import pagination_params
from src.models.team import Team
from src.schemas.team import TeamRead

router = APIRouter(prefix="/teams", tags=["teams"])


@router.get("", response_model=list[TeamRead])
def list_teams(
    pagination: dict = Depends(pagination_params),
    db: Session = Depends(get_db),
) -> list[Team]:
    """Return a paginated list of all NBA teams."""
    return (
        db.query(Team)
        .order_by(Team.full_name)
        .offset(pagination["skip"])
        .limit(pagination["limit"])
        .all()
    )


@router.get("/{team_id}", response_model=TeamRead)
def get_team(team_id: int, db: Session = Depends(get_db)) -> Team:
    """Return a single team by its nba_api team ID."""
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail=f"Team {team_id} not found")
    return team
