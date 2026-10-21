from xgboost import XGBClassifier
from src.database import SessionLocal
from src.modeling.dataset import load_training_dataset
from src.modeling.validation import select_hyperparameters

def main():
    print("Loading dataset...")
    with SessionLocal() as session:
        df = load_training_dataset(session)

    xgb_param_grid = {
        "n_estimators": [100, 300],
        "max_depth": [2, 3, 5],
        "learning_rate": [0.05, 0.1],
        "reg_lambda": [1, 5],
        "random_state": [42]
    }
    
    hp_train_seasons = ["2020-21", "2021-22"]
    hp_val_season = "2022-23"
    
    print("Selecting XGBoost Hyperparameters...")
    best_params = select_hyperparameters(df, XGBClassifier, xgb_param_grid, hp_train_seasons, hp_val_season, scale_features=False)
    print("XGBoost Best params:", best_params)

if __name__ == "__main__":
    main()
