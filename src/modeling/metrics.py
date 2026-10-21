"""Evaluation metrics for M1 classifier.

Provides log-loss, Brier score, accuracy, and a calibration summary
(binned predicted probability vs observed frequency). These are the
standard metrics for evaluating probabilistic classifiers in sports
prediction contexts.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, log_loss

from src.modeling.validation import FoldResult


def summarize_folds(results: list[FoldResult]) -> pd.DataFrame:
    """Create a summary table of all walk-forward fold results.

    Returns a DataFrame with one row per fold, plus an "Overall" row
    averaging across folds (macro average — each fold weighted equally).
    """
    rows = []
    for r in results:
        rows.append({
            "fold": r.fold_number,
            "test_season": r.test_season,
            "n_train": r.n_train,
            "n_test": r.n_test,
            "log_loss": r.log_loss,
            "brier_score": r.brier_score,
            "accuracy": r.accuracy,
            "log_loss_stable": r.log_loss_stable,
            "log_loss_early": r.log_loss_early,
            "brier_score_stable": r.brier_score_stable,
            "brier_score_early": r.brier_score_early,
            "accuracy_stable": r.accuracy_stable,
            "accuracy_early": r.accuracy_early,
        })

    df = pd.DataFrame(rows)

    # Add macro-average row
    avg = df.select_dtypes(include=[np.number]).mean()
    avg["fold"] = "Avg"
    avg["test_season"] = "—"
    df = pd.concat([df, pd.DataFrame([avg])], ignore_index=True)

    return df


def calibration_table(
    y_true: np.ndarray,
    y_proba: np.ndarray,
    n_bins: int = 10,
) -> pd.DataFrame:
    """Compute a calibration table: binned predicted probability vs
    observed win rate.

    For a well-calibrated model, the "observed_rate" column should
    roughly match the "mean_predicted" column in each bin.

    Args:
        y_true: Actual outcomes (0/1).
        y_proba: Predicted probabilities of class 1.
        n_bins: Number of equal-width bins.

    Returns:
        DataFrame with columns: bin_lower, bin_upper, mean_predicted,
        observed_rate, count.
    """
    bin_edges = np.linspace(0, 1, n_bins + 1)
    rows = []

    for i in range(n_bins):
        lo, hi = bin_edges[i], bin_edges[i + 1]
        mask = (y_proba >= lo) & (y_proba < hi) if i < n_bins - 1 else (y_proba >= lo)

        count = mask.sum()
        if count == 0:
            rows.append({
                "bin_lower": lo,
                "bin_upper": hi,
                "mean_predicted": None,
                "observed_rate": None,
                "count": 0,
            })
        else:
            rows.append({
                "bin_lower": lo,
                "bin_upper": hi,
                "mean_predicted": float(y_proba[mask].mean()),
                "observed_rate": float(y_true[mask].mean()),
                "count": int(count),
            })

    return pd.DataFrame(rows)
