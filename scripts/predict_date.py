"""Generate win-probability predictions for all games on a given date.

Reuses the exact same feature-query pattern as dataset.py's
load_training_dataset(), filtered to a single date. Trains the Fold 5
LR model (all seasons through 2024-25), then predicts each game on the
target date.

Usage:
    python scripts/predict_date.py --date 2026-03-15
"""

from __future__ import annotations

import argparse
import os
import sys

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sqlalchemy import text

from src.database import SessionLocal
from src.modeling.dataset import FEATURE_COLUMNS, TARGET_COLUMN, load_training_dataset
from src.modeling.report import render_predictions_html


# Fold 5 training seasons (same as validation.py's default folds)
FOLD5_TRAIN_SEASONS = [
    "2018-19", "2019-20", "2020-21", "2021-22",
    "2022-23", "2023-24", "2024-25",
]

# LR best params (frozen from HP search)
LR_PARAMS = {"C": 0.01, "penalty": "l2", "solver": "lbfgs", "max_iter": 1000}


def load_games_for_date(session, target_date: str) -> pd.DataFrame:
    """Load feature vectors for all games on a specific date.

    Uses the same SQL pattern as load_training_dataset() but filtered
    to a single game_date. This reuses the point-in-time invariant
    already enforced at write-time in team_game_features.
    """
    query = text("""
        SELECT
            tgf.game_id,
            tgf.game_date,
            g.season,

            -- Team abbreviations for display
            ht.abbreviation AS home_team,
            at.abbreviation AS away_team,

            -- Absolute ratings
            tgf.glicko_rating   AS home_glicko_rating,
            tgf.opp_glicko_rating AS away_glicko_rating,

            -- Differential features (home - away)
            (tgf.glicko_rating - tgf.opp_glicko_rating) AS delta_glicko_rating,
            (tgf.ewma_efg_pct  - tgf.opp_ewma_efg_pct)  AS delta_ewma_efg,
            (tgf.ewma_tov_pct  - tgf.opp_ewma_tov_pct)  AS delta_ewma_tov,
            (tgf.ewma_oreb_pct - tgf.opp_ewma_oreb_pct) AS delta_ewma_oreb,
            (tgf.ewma_ftr      - tgf.opp_ewma_ftr)       AS delta_ewma_ftr,

            -- Rest days (absolute, not differenced)
            tgf.rest_days     AS home_rest_days,
            tgf.opp_rest_days AS away_rest_days,

            tgf.is_home

        FROM team_game_features tgf
        JOIN games g ON g.game_id = tgf.game_id
        JOIN teams ht ON ht.team_id = g.home_team_id
        JOIN teams at ON at.team_id = g.away_team_id

        WHERE
            tgf.is_home = true
            AND tgf.game_date = :target_date
            AND tgf.ewma_efg_pct IS NOT NULL
            AND tgf.opp_ewma_efg_pct IS NOT NULL

        ORDER BY tgf.game_id ASC
    """)

    result = session.execute(query, {"target_date": target_date})
    rows = result.fetchall()
    columns = list(result.keys())
    df = pd.DataFrame(rows, columns=columns)

    # Cast numeric columns
    for col in FEATURE_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


def main():
    parser = argparse.ArgumentParser(description="Generate predictions for a date")
    parser.add_argument("--date", required=True, help="Target date (YYYY-MM-DD)")
    args = parser.parse_args()

    target_date = args.date
    print(f"Generating predictions for {target_date}...")

    with SessionLocal() as session:
        # Step 1: Train Fold 5 model
        print("Loading training dataset (Fold 5: seasons 2018-19 through 2024-25)...")
        df_train = load_training_dataset(session)

        train_mask = df_train["season"].isin(FOLD5_TRAIN_SEASONS)
        X_train = df_train.loc[train_mask, FEATURE_COLUMNS].values
        y_train = df_train.loc[train_mask, TARGET_COLUMN].values

        scaler = StandardScaler()
        X_train_scaled = scaler.fit_transform(X_train)

        model = LogisticRegression(**LR_PARAMS)
        model.fit(X_train_scaled, y_train)
        print(f"Trained on {len(X_train)} games.")

        # Step 2: Load games for the target date
        print(f"Loading games for {target_date}...")
        df_date = load_games_for_date(session, target_date)

    if df_date.empty:
        print(f"No games found for {target_date} with complete features.")
        sys.exit(1)

    print(f"Found {len(df_date)} games.")

    # Step 3: Predict
    X_date = df_date[FEATURE_COLUMNS].values
    X_date_scaled = scaler.transform(X_date)
    probas = model.predict_proba(X_date_scaled)[:, 1]

    # Step 4: Compute per-feature log-odds contributions
    coefs = model.coef_[0]
    intercept = model.intercept_[0]

    games_for_report = []
    for idx, (_, row) in enumerate(df_date.iterrows()):
        x_scaled = X_date_scaled[idx]
        contributions = []
        for i, feat_name in enumerate(FEATURE_COLUMNS):
            contributions.append({
                "name": feat_name,
                "value": float(coefs[i] * x_scaled[i]),
            })

        game_data = {
            "home_team": row["home_team"],
            "away_team": row["away_team"],
            "game_id": row["game_id"],
            "p_home_win": float(probas[idx]),
            "contributions": contributions,
        }
        games_for_report.append(game_data)

        print(f"  {row['away_team']} @ {row['home_team']}: "
              f"P(home) = {probas[idx]:.4f}")

    # Step 5: Generate HTML
    html = render_predictions_html(target_date, games_for_report)

    output_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "outputs")
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, f"predictions_{target_date}.html")

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"\nHTML report written to: {output_path}")

    # Step 6: Sanity check — verify first game's probability via manual computation
    print("\n--- Sanity Check (first game) ---")
    first_game = games_for_report[0]
    x_raw = df_date.iloc[0][FEATURE_COLUMNS].values.reshape(1, -1)
    x_sc = scaler.transform(x_raw)
    manual_proba = model.predict_proba(x_sc)[0, 1]

    # Also compute via sigmoid(dot)
    dot = float(np.dot(coefs, x_sc[0]) + intercept)
    sigmoid_prob = 1.0 / (1.0 + np.exp(-dot))

    print(f"  Game: {first_game['away_team']} @ {first_game['home_team']} "
          f"(game_id={first_game['game_id']})")
    print(f"  predict_proba:  {manual_proba:.6f}")
    print(f"  manual sigmoid: {sigmoid_prob:.6f}")
    print(f"  report value:   {first_game['p_home_win']:.6f}")

    assert abs(manual_proba - first_game["p_home_win"]) < 1e-6, \
        "Report probability does not match predict_proba!"
    assert abs(sigmoid_prob - manual_proba) < 1e-6, \
        "Manual sigmoid does not match predict_proba!"
    print("  OK: All values match.")


if __name__ == "__main__":
    main()
