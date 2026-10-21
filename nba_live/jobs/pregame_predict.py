"""Pregame prediction freeze — Fast Mode / Phase 0 hardened implementation.

Loads the saved Fold 5 LogisticRegression model and fitted StandardScaler from disk.
Predicts win probabilities using the team feature state snapshot without database dependency.
Ensures immutable prediction files, model version stamping, and tip-off safety guards.
"""

from __future__ import annotations

import glob
import hashlib
import json
import logging
import os
import subprocess
from datetime import date, datetime, timezone
from typing import Any

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from nba_live.config import get_live_settings

logger = logging.getLogger(__name__)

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

# Cached in-memory instances
_cached_model: LogisticRegression | None = None
_cached_scaler: StandardScaler | None = None
_cached_version: str | None = None
_cached_feature_state: dict[str, Any] | None = None


def get_git_sha() -> str:
    """Return the current short git commit SHA, or empty string if unavailable."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def compute_model_version(model_path: str, scaler_path: str) -> str:
    """Compute short hash of model + scaler files (sha256[:8], excluding git SHA)."""
    hasher = hashlib.sha256()
    try:
        with open(model_path, "rb") as f:
            hasher.update(f.read())
        with open(scaler_path, "rb") as f:
            hasher.update(f.read())
        return hasher.hexdigest()[:8]
    except Exception as exc:
        logger.warning("failed_to_hash_artifacts exc=%s", exc)
        return "nohash"


def load_model_and_scaler() -> tuple[LogisticRegression, StandardScaler, str]:
    """Load Fold 5 model, fitted scaler, and computed model_version string."""
    global _cached_model, _cached_scaler, _cached_version
    if _cached_model is not None and _cached_scaler is not None and _cached_version is not None:
        return _cached_model, _cached_scaler, _cached_version

    settings = get_live_settings()
    model_path = os.getenv("MODEL_PATH", os.path.join("models", "fold5_model.joblib"))
    scaler_path = os.getenv("SCALER_PATH", os.path.join("models", "fold5_scaler.joblib"))

    if not os.path.exists(model_path) or not os.path.exists(scaler_path):
        logger.info("Model artifacts not found on disk; running export_model...")
        from scripts.export_model import export_model
        export_model(output_dir=os.path.dirname(model_path) or "models")

    _cached_model = joblib.load(model_path)
    _cached_scaler = joblib.load(scaler_path)
    _cached_version = compute_model_version(model_path, scaler_path)

    logger.info("model_and_scaler_loaded version=%s", _cached_version)
    return _cached_model, _cached_scaler, _cached_version


def load_feature_state(reload: bool = False) -> dict[str, Any]:
    """Load team feature state snapshot."""
    global _cached_feature_state
    if _cached_feature_state is not None and not reload:
        return _cached_feature_state

    state_path = os.getenv("FEATURE_STATE_PATH", os.path.join("data", "feature_state.json"))
    if not os.path.exists(state_path):
        from scripts.export_feature_state import export_feature_state
        export_feature_state(output_path=state_path)

    with open(state_path, "r", encoding="utf-8") as f:
        _cached_feature_state = json.load(f)

    logger.info(
        "feature_state_loaded as_of=%s source=%s teams_count=%d",
        _cached_feature_state.get("as_of_date"),
        _cached_feature_state.get("source"),
        len(_cached_feature_state.get("teams", {})),
    )
    return _cached_feature_state


def _compute_rest_days(game_date_str: str, last_game_date_str: str | None) -> float:
    """Compute rest days matching training logic: (game_date - last_date).days - 1."""
    if not last_game_date_str:
        return 3.0  # approximate average
    try:
        g_d = date.fromisoformat(game_date_str)
        l_d = date.fromisoformat(last_game_date_str)
        days = (g_d - l_d).days - 1
        return float(max(days, 0))
    except Exception:
        return 3.0


def find_existing_prediction(predictions_dir: str, game_id: str, kind: str) -> str | None:
    """Find existing prediction file for (game_id, kind) regardless of model version."""
    pattern = os.path.join(predictions_dir, "*", f"{game_id}_{kind}_*.json")
    matches = glob.glob(pattern)
    if matches:
        return sorted(matches)[0]
    return None


def prediction_exists(predictions_dir: str, game_id: str, kind: str) -> bool:
    """Check if prediction for (game_id, kind) already exists."""
    return find_existing_prediction(predictions_dir, game_id, kind) is not None


async def freeze_pregame_prediction(
    *,
    game_id: str,
    game_date_et: str,
    home_tricode: str,
    away_tricode: str,
    kind: str,  # "pregame_t20", "pregame_t5", or "pregame_late"
    tip_utc: datetime | None = None,
    predictions_dir: str | None = None,
) -> str | None:
    """Freeze a pregame prediction for a single game.

    Immutable: Keyed strictly on (game_id, kind). If any prediction file exists
    for this (game_id, kind), returns that existing file path and never writes a second file.
    Safety: Never predicts a game that has already tipped off.
    """
    settings = get_live_settings()
    predictions_dir = predictions_dir or settings.predictions_dir
    now_utc = datetime.now(timezone.utc)

    # 1. Check immutability guard FIRST (key is (game_id, kind) only)
    existing_file = find_existing_prediction(predictions_dir, game_id, kind)
    if existing_file:
        logger.info(
            "prediction_already_exists game_id=%s kind=%s path=%s — returning existing",
            game_id, kind, existing_file,
        )
        return existing_file

    # 2. Check tip-off guard
    if tip_utc is not None:
        if tip_utc.tzinfo is None:
            tip_utc = tip_utc.replace(tzinfo=timezone.utc)
        minutes_before_tip = (tip_utc - now_utc).total_seconds() / 60.0
        if minutes_before_tip <= 0:
            logger.warning(
                "prediction_skipped_already_tipped game_id=%s tip_utc=%s now_utc=%s",
                game_id, tip_utc.isoformat(), now_utc.isoformat(),
            )
            return None
    else:
        minutes_before_tip = 20.0 if kind == "pregame_t20" else (5.0 if kind == "pregame_t5" else 10.0)

    # 3. Update feature state incrementally before predicting
    try:
        from nba_live.jobs.update_state import update_feature_state
        update_feature_state()
    except Exception as exc:
        logger.warning("pre_predict_update_state_failed exc=%s", exc)

    # 4. Load model & scaler
    try:
        model, scaler, model_ver = load_model_and_scaler()
    except Exception as exc:
        logger.error("model_load_failed game_id=%s exc=%s", game_id, exc)
        return None

    # 5. Load feature state snapshot
    try:
        feature_state = load_feature_state(reload=True)
    except Exception as exc:
        logger.error("feature_state_load_failed game_id=%s exc=%s", game_id, exc)
        return None

    teams = feature_state.get("teams", {})
    home_stats = teams.get(home_tricode, {})
    away_stats = teams.get(away_tricode, {})

    home_glicko = float(home_stats.get("glicko_rating", 1500.0))
    away_glicko = float(away_stats.get("glicko_rating", 1500.0))
    home_efg = float(home_stats.get("ewma_efg_pct", 0.535))
    away_efg = float(away_stats.get("ewma_efg_pct", 0.535))
    home_tov = float(home_stats.get("ewma_tov_pct", 0.130))
    away_tov = float(away_stats.get("ewma_tov_pct", 0.130))
    home_oreb = float(home_stats.get("ewma_oreb_pct", 0.275))
    away_oreb = float(away_stats.get("ewma_oreb_pct", 0.275))
    home_ftr = float(home_stats.get("ewma_ftr", 0.210))
    away_ftr = float(away_stats.get("ewma_ftr", 0.210))

    home_rest = _compute_rest_days(game_date_et, home_stats.get("last_game_date"))
    away_rest = _compute_rest_days(game_date_et, away_stats.get("last_game_date"))

    raw_features: dict[str, float] = {
        "delta_glicko_rating": home_glicko - away_glicko,
        "delta_ewma_efg": home_efg - away_efg,
        "delta_ewma_tov": home_tov - away_tov,
        "delta_ewma_oreb": home_oreb - away_oreb,
        "delta_ewma_ftr": home_ftr - away_ftr,
        "home_glicko_rating": home_glicko,
        "away_glicko_rating": away_glicko,
        "home_rest_days": home_rest,
        "away_rest_days": away_rest,
    }

    import pandas as pd

    # Order raw features exactly as FEATURE_COLUMNS
    raw_vector = [raw_features[col] for col in FEATURE_COLUMNS]
    df_raw = pd.DataFrame([raw_vector], columns=FEATURE_COLUMNS)

    # Scale features
    x_scaled = scaler.transform(df_raw)
    scaled_features = {col: float(x_scaled[0][i]) for i, col in enumerate(FEATURE_COLUMNS)}
    df_scaled = pd.DataFrame(x_scaled, columns=FEATURE_COLUMNS)

    # Predict
    prob = float(model.predict_proba(df_scaled)[0, 1])

    feature_state_as_of = {
        "date": feature_state.get("as_of_date"),
        "last_game_id": feature_state.get("as_of_game_id"),
    }
    n_games_applied = feature_state.get("n_games_applied_this_season", 0)
    git_sha = get_git_sha()

    payload = {
        "game_id": game_id,
        "kind": kind,
        "model_version": model_ver,
        "git_sha": git_sha,
        "feature_state_as_of": feature_state_as_of,
        "n_games_applied_this_season": n_games_applied,
        "made_at": now_utc.isoformat(),
        "tip_utc": tip_utc.isoformat() if tip_utc else None,
        "minutes_before_tip": round(minutes_before_tip, 2),
        "game_date_et": game_date_et,
        "home_tricode": home_tricode,
        "away_tricode": away_tricode,
        "raw_features": raw_features,
        "scaled_features": scaled_features,
        "home_win_prob": round(prob, 4),
    }

    utc_ts = now_utc.strftime("%Y%m%dT%H%M%SZ")
    out_dir = os.path.join(predictions_dir, game_date_et)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{game_id}_{kind}_{model_ver}_{utc_ts}.json")

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    logger.info(
        "prediction_frozen game_id=%s kind=%s prob=%.4f model_version=%s git_sha=%s path=%s",
        game_id, kind, prob, model_ver, git_sha, out_path,
    )
    return out_path
