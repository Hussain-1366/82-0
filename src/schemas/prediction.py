"""Pydantic schemas for prediction responses (M2 stub).

These schemas are defined now to establish the API contract, but the
prediction endpoints won't be implemented until Milestone 2 (SHAP
explainability + LightGBM integration).
"""

from pydantic import BaseModel

from src.schemas.team import TeamRead


class PredictionRead(BaseModel):
    """Win probability and spread prediction for a single game.

    The ``shap_features`` field will hold per-feature SHAP values once
    M2 lands — it's typed as a list of dicts for flexibility during
    initial development.
    """

    game_id: str
    home_team: TeamRead
    away_team: TeamRead
    home_win_probability: float
    predicted_spread: float
    # M2: SHAP explanations will go here
    # shap_features: list[dict[str, float]] | None = None
