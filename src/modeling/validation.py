"""Walk-forward validation with strict hyperparameter isolation.

Two non-interchangeable entry points:

1. ``select_hyperparameters()`` — called ONCE before the fold loop.
   Runs a grid search on an inner split (HP-Train / HP-Val) that never
   touches any test season. Returns a frozen dict of best params.

2. ``run_walk_forward_folds()`` — takes a frozen param dict and evaluates
   across chronologically expanding folds. Never calls any search
   internally. The API makes it structurally impossible to search
   inside the fold loop.

This ensures that hyperparameter choices cannot leak information from
future test seasons back into the model.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import structlog
from scipy.stats import norm
from sklearn.base import BaseEstimator, clone
from sklearn.metrics import brier_score_loss, log_loss
from sklearn.model_selection import ParameterGrid
from sklearn.preprocessing import StandardScaler

from src.modeling.dataset import FEATURE_COLUMNS, TARGET_COLUMN

logger = structlog.get_logger()


@dataclass
class FoldResult:
    """Results from one walk-forward fold."""

    fold_number: int
    train_seasons: list[str]
    test_season: str
    n_train: int
    n_test: int
    log_loss: float
    brier_score: float
    accuracy: float
    # Separate metrics for early-season vs stable games
    log_loss_stable: float | None = None
    log_loss_early: float | None = None
    brier_score_stable: float | None = None
    brier_score_early: float | None = None
    accuracy_stable: float | None = None
    accuracy_early: float | None = None
    # Naive baseline metrics
    naive_log_loss: float | None = None
    naive_brier_score: float | None = None
    naive_accuracy: float | None = None
    # Vegas benchmark metrics
    vegas_log_loss: float | None = None
    vegas_brier_score: float | None = None
    vegas_accuracy: float | None = None
    vegas_correlation: float | None = None
    sigma: float | None = None
    # The trained model for this fold (for manual coefficient checks)
    model: BaseEstimator | None = field(default=None, repr=False)
    # The scaler applied to the features in this fold
    scaler: StandardScaler | None = field(default=None, repr=False)


def get_default_folds(seasons: list[str]) -> list[dict]:
    """Build the default walk-forward fold schedule.

    Given seasons sorted chronologically, creates expanding training
    windows:
        Fold 1: Train = seasons[0:3], Test = seasons[3]
        Fold 2: Train = seasons[0:4], Test = seasons[4]
        Fold 3: Train = seasons[0:5], Test = seasons[5]

    Requires at least 4 seasons. The first 3 are always in the initial
    training window. Each subsequent season becomes a test fold.
    """
    sorted_seasons = sorted(seasons)
    if len(sorted_seasons) < 4:
        raise ValueError(
            f"Need at least 4 seasons for walk-forward validation, "
            f"got {len(sorted_seasons)}: {sorted_seasons}"
        )

    folds = []
    for i in range(3, len(sorted_seasons)):
        folds.append({
            "train_seasons": sorted_seasons[:i],
            "test_season": sorted_seasons[i],
        })
    return folds


def select_hyperparameters(
    df: pd.DataFrame,
    model_class: type[BaseEstimator],
    param_grid: dict,
    hp_train_seasons: list[str],
    hp_val_season: str,
    scale_features: bool = True,
    feature_columns: list[str] | None = None,
) -> dict:
    """Select hyperparameters using a strict inner split.

    This function runs ONCE, before the walk-forward fold loop. It:
    1. Splits ``df`` into HP-Train (hp_train_seasons) and HP-Val
       (hp_val_season)
    2. Fits every param combination on HP-Train, scores on HP-Val
    3. Returns the best params as a plain dict

    The returned dict is passed to ``run_walk_forward_folds`` as
    ``fixed_params`` and is never modified.

    **CRITICAL**: ``hp_val_season`` and ``hp_train_seasons`` must NOT
    include any season that will appear as a test season in the
    walk-forward folds. This is enforced by the caller.

    Args:
        df: Full training DataFrame from ``load_training_dataset()``.
        model_class: The sklearn-compatible estimator class (e.g.,
            ``LogisticRegression``).
        param_grid: Dict of param names → lists of values to search.
        hp_train_seasons: Seasons to use as inner training data.
        hp_val_season: Single season to use as inner validation.
        scale_features: If True, uses StandardScaler.

    Returns:
        Dict of best hyperparameters (unfrozen copy — the caller should
        not modify it after passing to ``run_walk_forward_folds``).
    """
    train_mask = df["season"].isin(hp_train_seasons)
    val_mask = df["season"] == hp_val_season

    if feature_columns is None:
        feature_columns = FEATURE_COLUMNS

    X_train_df = df.loc[train_mask, feature_columns]
    y_train = df.loc[train_mask, TARGET_COLUMN].values
    X_val_df = df.loc[val_mask, feature_columns]
    y_val = df.loc[val_mask, TARGET_COLUMN].values

    assert not X_train_df.isnull().any().any(), "NaNs present in X_train (HP search)"
    assert not X_val_df.isnull().any().any(), "NaNs present in X_val (HP search)"

    if scale_features:
        scaler = StandardScaler()
        X_train = scaler.fit_transform(X_train_df.values)
        X_val = scaler.transform(X_val_df.values)
    else:
        X_train = X_train_df.values
        X_val = X_val_df.values

    logger.info(
        "hp_search_start",
        hp_train_seasons=hp_train_seasons,
        hp_val_season=hp_val_season,
        n_train=len(X_train),
        n_val=len(X_val),
        n_combos=len(list(ParameterGrid(param_grid))),
    )

    best_loss = float("inf")
    best_params = {}

    for params in ParameterGrid(param_grid):
        model = model_class(**params)
        model.fit(X_train, y_train)

        y_proba = model.predict_proba(X_val)[:, 1]
        loss = log_loss(y_val, y_proba)
        
        print(f"  [HP Search] {params} -> log_loss: {loss:.4f}")

        if loss < best_loss:
            best_loss = loss
            best_params = dict(params)

    logger.info(
        "hp_search_complete",
        best_params=best_params,
        best_val_log_loss=f"{best_loss:.4f}",
    )

    return best_params


def run_walk_forward_folds(
    df: pd.DataFrame,
    model_class: type[BaseEstimator],
    fixed_params: dict,
    folds: list[dict] | None = None,
    scale_features: bool = True,
    feature_columns: list[str] | None = None,
) -> list[FoldResult]:
    """Run walk-forward evaluation with FIXED hyperparameters.

    This function NEVER searches for hyperparameters. It takes
    ``fixed_params`` and applies them identically to every fold.
    The trained model for each fold is stored in the ``FoldResult``
    for later manual inspection (e.g., the coefficient hand-check).

    Args:
        df: Full training DataFrame from ``load_training_dataset()``.
        model_class: The sklearn-compatible estimator class.
        fixed_params: Hyperparameters returned by
            ``select_hyperparameters()``. Applied to every fold.
        folds: List of fold dicts with ``train_seasons`` and
            ``test_season``. If None, uses ``get_default_folds()``.
        scale_features: If True, uses StandardScaler.

    Returns:
        List of ``FoldResult`` objects, one per fold.
    """
    if folds is None:
        all_seasons = sorted(df["season"].unique().tolist())
        folds = get_default_folds(all_seasons)

    results = []

    for i, fold in enumerate(folds, start=1):
        train_seasons = fold["train_seasons"]
        test_season = fold["test_season"]

        train_mask = df["season"].isin(train_seasons)
        test_mask = df["season"] == test_season

        if feature_columns is None:
            feature_columns = FEATURE_COLUMNS

        X_train_df = df.loc[train_mask, feature_columns]
        y_train = df.loc[train_mask, TARGET_COLUMN].values
        X_test_df = df.loc[test_mask, feature_columns]
        y_test = df.loc[test_mask, TARGET_COLUMN].values

        assert not X_train_df.isnull().any().any(), f"NaNs present in X_train (fold {i})"
        assert not X_test_df.isnull().any().any(), f"NaNs present in X_test (fold {i})"

        if scale_features:
            scaler = StandardScaler()
            X_train = scaler.fit_transform(X_train_df.values)
            X_test = scaler.transform(X_test_df.values)
        else:
            scaler = None
            X_train = X_train_df.values
            X_test = X_test_df.values

        # Fit with FIXED params — no search here
        model = model_class(**fixed_params)
        model.fit(X_train, y_train)

        y_proba = model.predict_proba(X_test)[:, 1]
        y_pred = model.predict(X_test)
        
        # Naive Baseline Calculation
        is_home_train = df.loc[train_mask, "is_home"].values
        is_home_test = df.loc[test_mask, "is_home"].values
        # Win rate for home teams in training data
        home_win_rate = np.mean(y_train[is_home_train])
        away_win_rate = 1.0 - home_win_rate
        # Predict home win rate for home teams, away win rate for away teams
        naive_proba = np.where(is_home_test, home_win_rate, away_win_rate)
        naive_pred = naive_proba > 0.5
        
        naive_log_loss_val = log_loss(y_test, naive_proba)
        naive_brier_score_val = brier_score_loss(y_test, naive_proba)
        naive_accuracy_val = float(np.mean(naive_pred == y_test))

        # Vegas Benchmark Calculation
        # Compute σ per fold from training data only: std(home_score - away_score)
        home_scores_train = df.loc[train_mask, "home_score"].values
        away_scores_train = df.loc[train_mask, "away_score"].values
        
        # Guard against NaN scores (though they shouldn't exist for final games)
        valid_scores_mask = ~np.isnan(home_scores_train) & ~np.isnan(away_scores_train)
        point_diffs = home_scores_train[valid_scores_mask] - away_scores_train[valid_scores_mask]
        
        sigma = float(np.std(point_diffs)) if len(point_diffs) > 0 else 13.5
        
        # Test set Vegas metrics
        spread_close_test = df.loc[test_mask, "spread_close"].values
        
        # Valid spread mask
        valid_spread = ~np.isnan(spread_close_test)
        if valid_spread.sum() > 0:
            vegas_proba = norm.cdf(spread_close_test[valid_spread] / sigma)
            vegas_pred = vegas_proba > 0.5
            y_test_vegas = y_test[valid_spread]
            y_proba_matched = y_proba[valid_spread]
            
            vegas_log_loss_val = log_loss(y_test_vegas, vegas_proba)
            vegas_brier_score_val = brier_score_loss(y_test_vegas, vegas_proba)
            vegas_accuracy_val = float(np.mean(vegas_pred == y_test_vegas))
            
            # Compute correlation between model proba and vegas proba
            vegas_correlation_val = float(np.corrcoef(y_proba_matched, vegas_proba)[0, 1])
        else:
            vegas_log_loss_val = vegas_brier_score_val = vegas_accuracy_val = vegas_correlation_val = None

        fold_result = FoldResult(
            fold_number=i,
            train_seasons=train_seasons,
            test_season=test_season,
            n_train=len(X_train),
            n_test=len(X_test),
            log_loss=log_loss(y_test, y_proba),
            brier_score=brier_score_loss(y_test, y_proba),
            accuracy=float(np.mean(y_pred == y_test)),
            naive_log_loss=naive_log_loss_val,
            naive_brier_score=naive_brier_score_val,
            naive_accuracy=naive_accuracy_val,
            vegas_log_loss=vegas_log_loss_val,
            vegas_brier_score=vegas_brier_score_val,
            vegas_accuracy=vegas_accuracy_val,
            vegas_correlation=vegas_correlation_val,
            sigma=sigma,
            model=model,
            scaler=scaler,
        )

        # Compute early-season vs stable metrics if flag exists
        test_df = df.loc[test_mask]
        if "is_early_season" in test_df.columns:
            early_mask_local = test_df["is_early_season"].values
            stable_mask_local = ~early_mask_local

            if stable_mask_local.sum() > 0:
                fold_result.log_loss_stable = log_loss(
                    y_test[stable_mask_local], y_proba[stable_mask_local]
                )
                fold_result.brier_score_stable = brier_score_loss(
                    y_test[stable_mask_local], y_proba[stable_mask_local]
                )
                fold_result.accuracy_stable = float(
                    np.mean(y_pred[stable_mask_local] == y_test[stable_mask_local])
                )

            if early_mask_local.sum() > 0:
                fold_result.log_loss_early = log_loss(
                    y_test[early_mask_local], y_proba[early_mask_local]
                )
                fold_result.brier_score_early = brier_score_loss(
                    y_test[early_mask_local], y_proba[early_mask_local]
                )
                fold_result.accuracy_early = float(
                    np.mean(y_pred[early_mask_local] == y_test[early_mask_local])
                )

        logger.info(
            "fold_complete",
            fold=i,
            train_seasons=train_seasons,
            test_season=test_season,
            n_train=fold_result.n_train,
            n_test=fold_result.n_test,
            log_loss=f"{fold_result.log_loss:.4f}",
            brier_score=f"{fold_result.brier_score:.4f}",
            accuracy=f"{fold_result.accuracy:.3f}",
        )

        results.append(fold_result)

    return results
