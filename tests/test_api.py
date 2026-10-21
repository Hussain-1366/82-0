"""Integration tests for the FastAPI router endpoints."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import pytest

from src.api.app import create_app
from src.database import get_db
from src.models import Base
from src.models.team import Team

# SQLite in-memory for fast API tests
TEST_DATABASE_URL = "sqlite:///:memory:"

engine = create_engine(TEST_DATABASE_URL, connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    try:
        db = TestingSessionLocal()
        yield db
    finally:
        db.close()


app = create_app()
app.dependency_overrides[get_db] = override_get_db

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_database():
    """Create fresh database tables for each test."""
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


def test_health_check():
    """Verify the health endpoint works and DB is accessible."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["database"] == "connected"


def test_get_teams_empty():
    """Verify empty teams list returns 200."""
    response = client.get("/api/v1/teams")
    assert response.status_code == 200
    assert response.json() == []


def test_get_teams_with_data():
    """Verify teams list returns correctly seeded data."""
    # Seed a team
    db = TestingSessionLocal()
    db.add(Team(team_id=1, abbreviation="BOS", full_name="Boston Celtics", conference="East", division="Atlantic"))
    db.commit()
    db.close()

    response = client.get("/api/v1/teams")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["abbreviation"] == "BOS"
    assert data[0]["team_id"] == 1


def test_get_game_not_found():
    """Verify 404 on missing game."""
    response = client.get("/api/v1/games/0022400000")
    assert response.status_code == 404
