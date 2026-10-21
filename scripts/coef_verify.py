"""
Standalone script for Step 7: Manual coefficient verification.
Requires the FoldResult for Fold 1 to be saved or passed.
"""
import numpy as np
from sqlalchemy import text
from src.database import SessionLocal

def run_verification(model, scaler, game_id, expected_y_proba):
    print(f"--- Verifying coefficients for game_id={game_id} ---")
    
    session = SessionLocal()
    # Pull raw feature vector from DB
    row = session.execute(text("""
        SELECT 
            (tgf.glicko_rating - tgf.opp_glicko_rating) AS delta_glicko_rating,
            (tgf.ewma_efg_pct  - tgf.opp_ewma_efg_pct)  AS delta_ewma_efg,
            (tgf.ewma_tov_pct  - tgf.opp_ewma_tov_pct)  AS delta_ewma_tov,
            (tgf.ewma_oreb_pct - tgf.opp_ewma_oreb_pct) AS delta_ewma_oreb,
            (tgf.ewma_ftr      - tgf.opp_ewma_ftr)       AS delta_ewma_ftr,
            tgf.glicko_rating AS home_glicko_rating, 
            tgf.opp_glicko_rating AS away_glicko_rating, 
            tgf.rest_days AS home_rest_days, 
            tgf.opp_rest_days AS away_rest_days
        FROM team_game_features tgf
        WHERE tgf.game_id = :game_id AND tgf.is_home = true
    """), {"game_id": game_id}).fetchone()
    session.close()

    if not row:
        print(f"Error: game_id {game_id} not found in team_game_features")
        return

    # Raw DB features
    x_raw = np.array(list(row), dtype=float)
    print("Raw DB feature vector:", x_raw)

    # 1. Transform features using the exact scaler from Step 5
    x_scaled = scaler.transform(x_raw.reshape(1, -1))[0]
    print("Scaled feature vector:", x_scaled)

    # 2. Manual computation: sigmoid(coef_ * x + intercept_)
    dot = float(np.dot(model.coef_[0], x_scaled) + model.intercept_[0])
    sigmoid_prob = 1.0 / (1.0 + np.exp(-dot))
    print(f"Manual sigmoid(dot={dot:.4f}): {sigmoid_prob:.6f}")

    # 3. model.predict_proba() on scaled features
    sklearn_prob = model.predict_proba(x_scaled.reshape(1, -1))[0, 1]
    print(f"sklearn predict_proba: {sklearn_prob:.6f}")

    # 4. Expected y_proba (saved during Step 5)
    print(f"Step 5 reported y_proba: {expected_y_proba:.6f}")

    # Assertions
    assert abs(sigmoid_prob - sklearn_prob) < 1e-6, "Manual computation does NOT match sklearn predict_proba!"
    assert abs(sklearn_prob - expected_y_proba) < 1e-6, "sklearn predict_proba does NOT match the value used in Step 5!"
    
    print("OK: All assertions passed.")
