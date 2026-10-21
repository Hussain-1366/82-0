"""Four Factors EWMA computation — pure Pandas, no DB dependency.

Computes the rolling Exponentially Weighted Moving Average of Dean
Oliver's Four Factors:

1. **eFG%** — Effective Field Goal Percentage
2. **TOV%** — Turnover Percentage
3. **ORB%** — Offensive Rebound Percentage
4. **FTr**  — Free Throw Rate

All functions operate on DataFrames and return DataFrames. The DB pull
and upsert happen in ``builder.py`` — this module is testable with
synthetic data.
"""

from __future__ import annotations

import pandas as pd

from src.config import get_settings


def derive_four_factors(df: pd.DataFrame) -> pd.DataFrame:
    """Derive per-game Four Factors from raw box score columns.

    Expects columns: ``fgm``, ``fga``, ``fg3m``, ``ftm``, ``fta``,
    ``oreb``, ``tov``, ``opp_dreb`` (opponent's defensive rebounds).

    Returns the input DataFrame with four new columns added:
    ``efg_pct``, ``tov_pct``, ``oreb_pct``, ``ftr``.
    """
    df = df.copy()

    # eFG% = (FGM + 0.5 * FG3M) / FGA
    df["efg_pct"] = (df["fgm"] + 0.5 * df["fg3m"]) / df["fga"]

    # TOV% = TOV / (FGA + 0.44 * FTA + TOV)
    df["tov_pct"] = df["tov"] / (df["fga"] + 0.44 * df["fta"] + df["tov"])

    # ORB% = OREB / (OREB + opponent DREB)
    # Requires ``opp_dreb`` column from the self-join query (Option A)
    df["oreb_pct"] = df["oreb"] / (df["oreb"] + df["opp_dreb"])

    # Dean Oliver's standard Free Throw Rate definition (FTA/FGA — attempts drawn, not makes)
    df["ftr"] = df["fta"] / df["fga"]

    return df


def apply_ewma(
    df: pd.DataFrame,
    columns: list[str] | None = None,
    halflife: int | None = None,
) -> pd.DataFrame:
    """Apply EWMA smoothing to the Four Factors columns.

    Args:
        df: DataFrame with per-game Four Factors (from ``derive_four_factors``).
            Must be sorted by ``game_date`` ascending.
        columns: Which columns to smooth. Defaults to the four factors.
        halflife: EWMA halflife in number of games. Defaults to the
                  ``EWMA_HALF_LIFE`` setting.

    Returns:
        DataFrame with ``ewma_`` prefixed columns added.
    """
    if columns is None:
        columns = ["efg_pct", "tov_pct", "oreb_pct", "ftr"]

    if halflife is None:
        halflife = get_settings().ewma_half_life

    df = df.copy()
    df = df.sort_values("game_date").reset_index(drop=True)

    for col in columns:
        df[f"ewma_{col}"] = (
            df[col]
            .ewm(halflife=halflife, min_periods=3)
            .mean()
        )

    return df


def compute_current_ewma(df: pd.DataFrame) -> dict[str, float | None]:
    """Compute and return the latest EWMA values for a team.

    Convenience wrapper: derives Four Factors, applies EWMA, and returns
    the final row's values as a dict ready for upsert.

    Args:
        df: Raw box score DataFrame sorted by game_date, with ``opp_dreb``.

    Returns:
        Dict with keys ``ewma_efg_pct``, ``ewma_tov_pct``,
        ``ewma_oreb_pct``, ``ewma_ftr``. Values are None if the team
        has fewer than ``min_periods`` games.
    """
    if df.empty:
        return {
            "ewma_efg_pct": None,
            "ewma_tov_pct": None,
            "ewma_oreb_pct": None,
            "ewma_ftr": None,
        }

    df = derive_four_factors(df)
    df = apply_ewma(df)

    last = df.iloc[-1]
    return {
        "ewma_efg_pct": None if pd.isna(last["ewma_efg_pct"]) else float(last["ewma_efg_pct"]),
        "ewma_tov_pct": None if pd.isna(last["ewma_tov_pct"]) else float(last["ewma_tov_pct"]),
        "ewma_oreb_pct": None if pd.isna(last["ewma_oreb_pct"]) else float(last["ewma_oreb_pct"]),
        "ewma_ftr": None if pd.isna(last["ewma_ftr"]) else float(last["ewma_ftr"]),
    }


def compute_ewma_series(
    df: pd.DataFrame,
    halflife: int | None = None,
) -> pd.DataFrame:
    """Compute EWMA values for EVERY row, using only that row's prior history.

    Unlike ``compute_current_ewma`` (which returns only the latest row's
    values), this function returns a DataFrame with one output row per
    input row.  The ``.shift(1)`` ensures that the EWMA value attached
    to row N reflects only games strictly *before* N — matching the
    lookahead-safe semantics of the live path.

    This is the vectorized bulk alternative used by the backfill path.
    Calling ``compute_current_ewma(df.iloc[:N+1])`` for every N gives
    identical results but is O(N²); this function is O(N).

    Args:
        df: Raw box score DataFrame with ``game_date`` and the columns
            expected by ``derive_four_factors``.
        halflife: EWMA halflife in number of games. Defaults to the
                  ``EWMA_HALF_LIFE`` setting.

    Returns:
        DataFrame indexed like the input, with columns ``game_id``,
        ``game_date``, ``ewma_efg_pct``, ``ewma_tov_pct``,
        ``ewma_oreb_pct``, ``ewma_ftr``.  Values are None/NaN for
        rows where insufficient prior history exists.
    """
    ewma_cols = ["efg_pct", "tov_pct", "oreb_pct", "ftr"]

    if df.empty:
        return pd.DataFrame(columns=[
            "game_id", "game_date",
            "ewma_efg_pct", "ewma_tov_pct", "ewma_oreb_pct", "ewma_ftr",
        ])

    if halflife is None:
        halflife = get_settings().ewma_half_life

    df = derive_four_factors(df)
    df = df.sort_values("game_date").reset_index(drop=True)

    for col in ewma_cols:
        # Compute the running EWMA, then shift down by 1 so that
        # the value at row N uses only rows 0..N-1 (strict < semantics).
        df[f"ewma_{col}"] = (
            df[col]
            .ewm(halflife=halflife, min_periods=3)
            .mean()
            .shift(1)
        )

    return df[["game_id", "game_date", "ewma_efg_pct", "ewma_tov_pct",
               "ewma_oreb_pct", "ewma_ftr"]].copy()
