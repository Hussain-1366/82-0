"""SQLAlchemy 2.0 ORM models — declarative base and re-exports.

Import `Base` for Alembic metadata discovery. All model classes are
re-exported here so that `from src.models import Base` in `alembic/env.py`
triggers registration of every table.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""

    pass


# Re-export all models so Alembic's `target_metadata = Base.metadata`
# picks up every table automatically.
from src.models.api_cache import ApiCache  # noqa: E402, F401
from src.models.box_score import TeamBoxScore  # noqa: E402, F401
from src.models.game import Game  # noqa: E402, F401
from src.models.injury_report import InjuryReport  # noqa: E402, F401
from src.models.rating_history import RatingHistory  # noqa: E402, F401
from src.models.team import Team  # noqa: E402, F401
from src.models.team_game_feature import TeamGameFeature  # noqa: E402, F401
