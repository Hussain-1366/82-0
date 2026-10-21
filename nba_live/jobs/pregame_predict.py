"""Pregame prediction freeze — Phase 0 implementation.

Calls the existing prediction machinery (``predict_date.py`` pattern:
refit Fold 5 LR from the DB, then predict) and writes the result to a
timestamped JSON file under ``predictions_dir``.

Design notes:
- Phase 0 is DB-dependent for the prediction step (requires the training
  Postgres DB to be accessible).  If the DB is down, the freeze fails
  loudly and the caller (scheduler) sends an alert.
- The prediction file is an immutable snapshot — never overwritten.
  The ``unique`` constraint from Phase 1+ is approximated here by
  skipping the freeze if a file for (game_id, kind) already exists.
- Model version is the fixed string from §15 Q6.
- Two freeze points: ``kind='pregame'`` (T-20) and ``kind='close'`` (T-5).

Output file format::

    predictions/{YYYY-MM-DD}/{game_id}_{kind}_{utc_timestamp}.json

File schema::

    {
      "game_id": "0022500976",
      "kind": "pregame",
      "model_version": "fold5-2024-25",
      "made_at": "2026-10-22T23:40:00Z",
      "game_date_et": "2026-10-22",
      "home_tricode": "OKC",
      "away_tricode": "MIN",
      "features": {<raw unscaled feature dict>},
      "home_win_prob": 0.6825,
      "contributions": [{...}]
    }
"""

from __future__ import annotations

import asyncio
import glob
import json
import logging
import os
from datetime import datetime, timezone

from nba_live.config import get_live_settings

logger = logging.getLogger(__name__)


def _prediction_exists(predictions_dir: str, game_id: str, kind: str) -> bool:
    """Return True if a prediction file for this (game_id, kind) already exists."""
    pattern = os.path.join(predictions_dir, "*", f"{game_id}_{kind}_*.json")
    return bool(glob.glob(pattern))


async def freeze_pregame_prediction(
    *,
    game_id: str,
    game_date_et: str,
    home_tricode: str,
    away_tricode: str,
    kind: str = "pregame",
) -> str | None:
    """Freeze a pregame prediction for a single game.

    Runs the prediction in a thread pool to avoid blocking the asyncio
    loop (the underlying SQLAlchemy calls are synchronous).

    Args:
        game_id: NBA game ID string.
        game_date_et: ET calendar date (YYYY-MM-DD) — used for the file path.
        home_tricode: Home team abbreviation (for display).
        away_tricode: Away team abbreviation (for display).
        kind: ``"pregame"`` or ``"close"``.

    Returns:
        Path to the written prediction file, or ``None`` if skipped/failed.
    """
    settings = get_live_settings()
    predictions_dir = settings.predictions_dir

    if _prediction_exists(predictions_dir, game_id, kind):
        logger.info(
            "prediction_already_frozen game_id=%s kind=%s — skipping",
            game_id, kind,
        )
        return None

    logger.info(
        "freezing_prediction game_id=%s kind=%s home=%s away=%s",
        game_id, kind, home_tricode, away_tricode,
    )

    # Run the synchronous prediction logic in a thread pool
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        None,
        _run_prediction_sync,
        game_id,
        game_date_et,
        home_tricode,
        away_tricode,
        kind,
        settings.model_version,
    )
    return result


def _run_prediction_sync(
    game_id: str,
    game_date_et: str,
    home_tricode: str,
    away_tricode: str,
    kind: str,
    model_version: str,
) -> str | None:
    """Synchronous prediction logic — runs in a thread executor.

    Replicates the pattern from ``scripts/predict_date.py`` exactly:
    1. Load training dataset (Fold 5 seasons).
    2. Fit StandardScaler + LogisticRegression.
    3. Load features for game_date_et from team_game_features.
    4. Find the row for game_id (must be is_home=True).
    5. Predict and write JSON.

    Returns the path to the written file, or None on failure.
    """
    try:
        # Import lazily to avoid circular deps and to keep the live module
        # usable even if the training DB is not configured.
        import numpy as np
        from sklearn.linear_model import LogisticRegression
        from sklearn.preprocessing import StandardScaler

        from src.database import SessionLocal
        from src.modeling.dataset import FEATURE_COLUMNS, TARGET_COLUMN, load_training_dataset
        from scripts.predict_date import load_games_for_date, FOLD5_TRAIN_SEASONS, LR_PARAMS
    except ImportError as exc:
        logger.error("prediction_import_error exc=%s", exc)
        return None

    try:
        with SessionLocal() as session:
            df_train = load_training_dataset(session)
            train_mask = df_train["season"].isin(FOLD5_TRAIN_SEASONS)
            X_train = df_train.loc[train_mask, FEATURE_COLUMNS].values
            y_train = df_train.loc[train_mask, TARGET_COLUMN].values

            scaler = StandardScaler()
            X_train_scaled = scaler.fit_transform(X_train)
            model = LogisticRegression(**LR_PARAMS)
            model.fit(X_train_scaled, y_train)

            df_date = load_games_for_date(session, game_date_et)

        if df_date.empty:
            logger.warning(
                "no_games_for_date date=%s game_id=%s", game_date_et, game_id,
            )
            return None

        # Filter to the specific game_id
        row_df = df_date[df_date["game_id"] == game_id]
        if row_df.empty:
            logger.warning(
                "game_not_found_in_features game_id=%s date=%s", game_id, game_date_et,
            )
            return None

        row = row_df.iloc[0]
        x_raw = row[FEATURE_COLUMNS].values.reshape(1, -1)
        x_scaled = scaler.transform(x_raw)
        prob = float(model.predict_proba(x_scaled)[0, 1])

        coefs = model.coef_[0]
        contributions = [
            {"name": feat, "value": float(coefs[i] * x_scaled[0][i])}
            for i, feat in enumerate(FEATURE_COLUMNS)
        ]
        raw_features = {feat: float(row[feat]) for feat in FEATURE_COLUMNS}

        prediction = {
            "game_id": game_id,
            "kind": kind,
            "model_version": model_version,
            "made_at": datetime.now(timezone.utc).isoformat(),
            "game_date_et": game_date_et,
            "home_tricode": home_tricode,
            "away_tricode": away_tricode,
            "features": raw_features,
            "home_win_prob": prob,
            "contributions": contributions,
        }

        # Write file
        settings = get_live_settings()
        utc_ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_dir = os.path.join(settings.predictions_dir, game_date_et)
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, f"{game_id}_{kind}_{utc_ts}.json")

        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(prediction, f, indent=2)

        logger.info(
            "prediction_frozen game_id=%s kind=%s prob=%.4f path=%s",
            game_id, kind, prob, out_path,
        )
        return out_path

    except Exception as exc:
        logger.error(
            "prediction_failed game_id=%s kind=%s exc=%s",
            game_id, kind, exc, exc_info=True,
        )
        return None
