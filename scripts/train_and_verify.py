from sklearn.linear_model import LogisticRegression
from xgboost import XGBClassifier
from src.database import SessionLocal
from src.modeling.dataset import load_training_dataset, FEATURE_COLUMNS, TARGET_COLUMN
from src.modeling.validation import select_hyperparameters, run_walk_forward_folds
from scripts.coef_verify import run_verification

def main():
    print("Loading dataset...")
    with SessionLocal() as session:
        df = load_training_dataset(session)

    print("\n--- Logistic Regression ---")
    lr_param_grid = {
        "C": [0.01, 0.1, 1.0], 
        "penalty": ["l2"], 
        "solver": ["lbfgs"], 
        "max_iter": [1000]
    }
    hp_train_seasons = ["2020-21", "2021-22"]
    hp_val_season = "2022-23"
    
    print("Selecting LR Hyperparameters...")
    lr_best_params = select_hyperparameters(df, LogisticRegression, lr_param_grid, hp_train_seasons, hp_val_season, scale_features=True)
    print("LR Best params:", lr_best_params)
    lr_results = run_walk_forward_folds(df, LogisticRegression, lr_best_params, scale_features=True)

    print("\n--- XGBoost ---")
    xgb_param_grid = {
        "n_estimators": [100, 300],
        "max_depth": [2, 3, 5],
        "learning_rate": [0.05, 0.1],
        "reg_lambda": [1, 5],
        "random_state": [42]
    }
    
    print("Selecting XGBoost Hyperparameters...")
    xgb_best_params = select_hyperparameters(df, XGBClassifier, xgb_param_grid, hp_train_seasons, hp_val_season, scale_features=False)
    print("XGBoost Best params:", xgb_best_params)
    xgb_results = run_walk_forward_folds(df, XGBClassifier, xgb_best_params, scale_features=False)

    print("\n--- Consolidated Fold Results ---")
    # Both result lists are guaranteed to match in fold_number and length
    for lr_res, xgb_res in zip(lr_results, xgb_results):
        v_log = f"{lr_res.vegas_log_loss:>8.4f}" if lr_res.vegas_log_loss is not None else f"{'N/A':>8}"
        v_bri = f"{lr_res.vegas_brier_score:>8.4f}" if lr_res.vegas_brier_score is not None else f"{'N/A':>8}"
        v_acc = f"{lr_res.vegas_accuracy:>8.4f}" if lr_res.vegas_accuracy is not None else f"{'N/A':>8}"
        
        lr_corr = lr_res.vegas_correlation if lr_res.vegas_correlation is not None else 0.0
        xgb_corr = xgb_res.vegas_correlation if xgb_res.vegas_correlation is not None else 0.0

        print(f"\nFold {lr_res.fold_number} ({lr_res.test_season}):  n_train={lr_res.n_train}  n_test={lr_res.n_test}  (sigma={lr_res.sigma:.2f})")
        print(f"  [Vegas Corr -> LR: {lr_corr:.4f} | XGB: {xgb_corr:.4f}]")
        print(f"  {'Metric':<10} {'LR(All)':>8} {'LR(Stb)':>8} {'LR(Ear)':>8} {'XGB(All)':>8} {'XGB(Stb)':>8} {'XGB(Ear)':>8} {'Naive':>8} {'Vegas':>8}")
        print(f"  {'Log Loss':<10} {lr_res.log_loss:>8.4f} {(lr_res.log_loss_stable or 0):>8.4f} {(lr_res.log_loss_early or 0):>8.4f} {xgb_res.log_loss:>8.4f} {(xgb_res.log_loss_stable or 0):>8.4f} {(xgb_res.log_loss_early or 0):>8.4f} {lr_res.naive_log_loss:>8.4f} {v_log}")
        print(f"  {'Brier':<10} {lr_res.brier_score:>8.4f} {(lr_res.brier_score_stable or 0):>8.4f} {(lr_res.brier_score_early or 0):>8.4f} {xgb_res.brier_score:>8.4f} {(xgb_res.brier_score_stable or 0):>8.4f} {(xgb_res.brier_score_early or 0):>8.4f} {lr_res.naive_brier_score:>8.4f} {v_bri}")
        print(f"  {'Accuracy':<10} {lr_res.accuracy:>8.4f} {(lr_res.accuracy_stable or 0):>8.4f} {(lr_res.accuracy_early or 0):>8.4f} {xgb_res.accuracy:>8.4f} {(xgb_res.accuracy_stable or 0):>8.4f} {(xgb_res.accuracy_early or 0):>8.4f} {lr_res.naive_accuracy:>8.4f} {v_acc}")

    print("\n--- Verifying XGBoost Determinism (Fold 1) ---")
    xgb_fold1 = xgb_results[0]
    test_mask = df["season"] == xgb_fold1.test_season
    df_test = df[test_mask]
    if not df_test.empty:
        game_row = df_test.iloc[0]
        x_raw = game_row[FEATURE_COLUMNS].values.reshape(1, -1)
        # Call predict proba twice
        proba_1 = xgb_fold1.model.predict_proba(x_raw)[0, 1]
        proba_2 = xgb_fold1.model.predict_proba(x_raw)[0, 1]
        print(f"Game ID: {game_row['game_id']}")
        print(f"Call 1: {proba_1:.6f}")
        print(f"Call 2: {proba_2:.6f}")
        assert abs(proba_1 - proba_2) < 1e-6, "XGBoost output is not deterministic!"
        print("OK: Determinism check passed.")
    else:
        print("No test games found for Fold 1.")

    print("\n--- XGBoost Feature Importances (Fold 5) ---")
    xgb_fold5 = xgb_results[-1]
    importances = xgb_fold5.model.feature_importances_
    
    # Sort descending
    feat_imps = sorted(zip(FEATURE_COLUMNS, importances), key=lambda x: x[1], reverse=True)
    for feat, imp in feat_imps:
        print(f"  {feat:<25} {imp:.4f}")

if __name__ == "__main__":
    main()
