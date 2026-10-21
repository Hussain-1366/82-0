"""Unit tests for immutable predictions and tip-off safety guards (Task 3)."""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timedelta, timezone

import pytest

from nba_live.jobs.pregame_predict import freeze_pregame_prediction, prediction_exists


@pytest.mark.asyncio
async def test_immutable_predictions(tmp_path, monkeypatch):
    test_pred_dir = str(tmp_path / "predictions")
    monkeypatch.setenv("PREDICTIONS_DIR", test_pred_dir)

    game_id = "0022699999"
    game_date_et = "2026-10-21"
    now_utc = datetime.now(timezone.utc)

    # 1. Prediction for a future game (T-20)
    future_tip = now_utc + timedelta(minutes=20)
    res_path = await freeze_pregame_prediction(
        game_id=game_id,
        game_date_et=game_date_et,
        home_tricode="OKC",
        away_tricode="MIN",
        kind="pregame_t20",
        tip_utc=future_tip,
    )
    assert res_path is not None
    assert os.path.exists(res_path)

    # Verify schema
    with open(res_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert data["game_id"] == game_id
    assert data["kind"] == "pregame_t20"
    assert "model_version" in data and len(data["model_version"]) > 0
    assert "made_at" in data
    assert "tip_utc" in data
    assert "minutes_before_tip" in data and data["minutes_before_tip"] > 0
    assert "raw_features" in data and len(data["raw_features"]) == 9
    assert "scaled_features" in data and len(data["scaled_features"]) == 9
    assert "home_win_prob" in data and 0.0 <= data["home_win_prob"] <= 1.0

    # 2. Immutable: Re-predicting the same game_id + kind + model_version must skip (return None)
    dup_res = await freeze_pregame_prediction(
        game_id=game_id,
        game_date_et=game_date_et,
        home_tricode="OKC",
        away_tricode="MIN",
        kind="pregame_t20",
        tip_utc=future_tip,
    )
    assert dup_res is None

    # 3. Tip-off guard: Never predict a game that has already tipped off
    past_tip = now_utc - timedelta(minutes=5)
    past_res = await freeze_pregame_prediction(
        game_id="0022699998",
        game_date_et=game_date_et,
        home_tricode="BOS",
        away_tricode="DET",
        kind="pregame_t20",
        tip_utc=past_tip,
    )
    assert past_res is None
