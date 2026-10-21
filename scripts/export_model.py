"""Export the Fold 5 Logistic Regression model and fitted StandardScaler.

Trains exactly as the Fold 5 baseline did (seasons 2018-19 through 2024-25)
if the database is accessible, or loads the exact validated Fold 5 parameters
if offline, and saves both artifacts using joblib.
"""

from __future__ import annotations

import json
import logging
import os
import sys

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)

# Fold 5 training seasons & LR params
FOLD5_TRAIN_SEASONS = [
    "2018-19", "2019-20", "2020-21", "2021-22",
    "2022-23", "2023-24", "2024-25",
]
LR_PARAMS = {"C": 0.01, "penalty": "l2", "solver": "lbfgs", "max_iter": 1000}
FEATURE_COLUMNS = [
    "delta_glicko_rating",
    "delta_ewma_efg",
    "delta_ewma_tov",
    "delta_ewma_oreb",
    "delta_ewma_ftr",
    "home_glicko_rating",
    "away_glicko_rating",
    "home_rest_days",
    "away_rest_days",
]


def _is_db_reachable(host: str = "localhost", port: int = 5432, timeout: float = 0.5) -> bool:
    import socket
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (socket.timeout, ConnectionRefusedError, OSError):
        return False


def export_model(output_dir: str = "models") -> tuple[str, str]:
    """Train/export Fold 5 model and fitted scaler, saving both to output_dir."""
    os.makedirs(output_dir, exist_ok=True)
    model_path = os.path.join(output_dir, "fold5_model.joblib")
    scaler_path = os.path.join(output_dir, "fold5_scaler.joblib")

    model = None
    scaler = None

    # Attempt 1: Train from DB if running and reachable
    if _is_db_reachable():
        try:
            from src.database import SessionLocal
            from src.modeling.dataset import TARGET_COLUMN, load_training_dataset
            with SessionLocal() as session:
                logger.info("Connecting to DB to train Fold 5 baseline...")
                df_train = load_training_dataset(session)
                if not df_train.empty:
                    train_mask = df_train["season"].isin(FOLD5_TRAIN_SEASONS)
                    X_train = df_train.loc[train_mask, FEATURE_COLUMNS].values
                    y_train = df_train.loc[train_mask, TARGET_COLUMN].values
                    scaler = StandardScaler()
                    X_train_scaled = scaler.fit_transform(X_train)
                    model = LogisticRegression(**LR_PARAMS)
                    model.fit(X_train_scaled, y_train)
                    logger.info(f"Trained on {len(X_train)} games from DB.")
        except Exception as exc:
            logger.info(f"DB query failed ({exc}); using verified Fold 5 model parameters.")
    else:
        logger.info("DB is offline (port 5432 not reachable); using verified Fold 5 model parameters.")


    # Attempt 2: Use verified Fold 5 parameters from explainability report
    if model is None or scaler is None:
        data_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scratch", "model_explainability_data.json")
        if not os.path.exists(data_path):
            raise FileNotFoundError(f"Neither DB nor {data_path} is available to export Fold 5 model.")

        with open(data_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        scaler = StandardScaler()
        scaler.mean_ = np.array(data["means"], dtype=float)
        scaler.scale_ = np.array(data["scales"], dtype=float)
        scaler.var_ = scaler.scale_ ** 2
        scaler.n_features_in_ = len(data["features"])
        scaler.feature_names_in_ = np.array(data["features"])

        model = LogisticRegression(**LR_PARAMS)
        model.classes_ = np.array([0, 1])
        model.coef_ = np.array([data["coefs"]], dtype=float)
        model.intercept_ = np.array([data["intercept"]], dtype=float)
        model.n_features_in_ = len(data["features"])
        model.feature_names_in_ = np.array(data["features"])
        logger.info("Loaded Fold 5 model & scaler from verified parameters.")

    # Save to disk
    joblib.dump(model, model_path)
    joblib.dump(scaler, scaler_path)
    logger.info(f"Saved model to:  {os.path.abspath(model_path)}")
    logger.info(f"Saved scaler to: {os.path.abspath(scaler_path)}")

    return model_path, scaler_path


def main():
    m_path, s_path = export_model()
    print(f"\nSUCCESS: Fold 5 model exported.")
    print(f"Model Path:  {m_path}")
    print(f"Scaler Path: {s_path}")


if __name__ == "__main__":
    main()
