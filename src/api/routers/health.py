"""Health check router."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.database import get_db

router = APIRouter(tags=["health"])


@router.get("/health", response_model=dict)
def health_check(db: Session = Depends(get_db)) -> dict:
    """Basic health check: confirms the API is up and the DB is reachable."""
    try:
        db.execute(text("SELECT 1"))
        db_status = "connected"
    except Exception:
        db_status = "unreachable"

    return {
        "status": "ok",
        "database": db_status,
    }
