"""Parity test for Fold 5 Logistic Regression model and StandardScaler.

Verifies:
- Model and scaler load cleanly from joblib.
- Features for MIN @ OKC (game 0022500976) yield P(home win) ~ 0.6825 (tol 0.002).
- Intercept is ~ 0.2521.
"""

from __future__ import annotations

import os
import joblib
import numpy as np
import pytest

from nba_live.jobs.pregame_predict import load_model_and_scaler, compute_model_version


def test_fold5_model_and_scaler_parity():
    # Load model and scaler
    model, scaler, model_ver = load_model_and_scaler()

    assert model is not None, "Model failed to load"
    assert scaler is not None, "Scaler failed to load"
    assert model_ver, "Model version string is empty"

    # Intercept check: about 0.2521
    intercept = float(model.intercept_[0])
    assert abs(intercept - 0.2521) < 0.001, f"Intercept {intercept} not within 0.001 of 0.2521"

    # Raw features for MIN @ OKC (0022500976) from explainability report:
    # 0: delta_glicko_rating = 141.541
    # 1: delta_ewma_efg      = -0.0207
    # 2: delta_ewma_tov      = -0.0212
    # 3: delta_ewma_oreb     = -0.0392
    # 4: delta_ewma_ftr      = -0.0446
    # 5: home_glicko_rating  = 1722.443
    # 6: away_glicko_rating  = 1580.902
    # 7: home_rest_days      = 2.0
    # 8: away_rest_days      = 1.0
    raw_values = [
        141.541,
        -0.0207,
        -0.0212,
        -0.0392,
        -0.0446,
        1722.443,
        1580.902,
        2.0,
        1.0,
    ]

    x_raw = np.array([raw_values], dtype=float)
    x_scaled = scaler.transform(x_raw)
    home_win_prob = float(model.predict_proba(x_scaled)[0, 1])

    # Assert home win probability is about 0.6825 (tolerance 0.002)
    assert abs(home_win_prob - 0.6825) <= 0.002, (
        f"Expected home win prob ~0.6825, got {home_win_prob:.6f}"
    )
