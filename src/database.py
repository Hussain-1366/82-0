"""Database engine, session factory, and FastAPI dependency.

Sync-only — no async engine. Uvicorn's thread pool handles concurrency
for the read-heavy API; the nightly pipeline is inherently sequential.
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.config import get_settings

engine = create_engine(
    get_settings().database_url,
    pool_pre_ping=True,  # reconnect on stale connections
    pool_size=5,
    max_overflow=10,
    echo=False,  # set True for SQL debugging
)

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a DB session and ensures cleanup.

    Usage in a router::

        @router.get("/teams")
        def list_teams(db: Session = Depends(get_db)):
            ...
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
