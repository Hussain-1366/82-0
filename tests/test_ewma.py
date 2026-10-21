"""Unit tests for EWMA Four Factors computation."""

import pandas as pd
import pytest

from src.features.four_factors import (
    apply_ewma,
    compute_current_ewma,
    compute_ewma_series,
    derive_four_factors,
)


@pytest.fixture
def sample_box_df() -> pd.DataFrame:
    """Create a sample DataFrame mimicking the DB pull output."""
    return pd.DataFrame({
        "game_id": [f"00{i}" for i in range(1, 11)],
        "game_date": pd.date_range("2025-10-20", periods=10, freq="2D"),
        "fgm": [40, 38, 42, 35, 44, 39, 41, 37, 43, 40],
        "fga": [88, 85, 90, 82, 92, 87, 89, 84, 91, 88],
        "fg3m": [12, 10, 14, 8, 15, 11, 13, 9, 14, 12],
        "ftm": [18, 19, 16, 22, 14, 20, 17, 21, 15, 18],
        "fta": [22, 24, 20, 28, 18, 25, 21, 26, 19, 22],
        "oreb": [10, 8, 12, 7, 11, 9, 10, 8, 13, 10],
        "tov": [12, 14, 10, 16, 9, 13, 11, 15, 10, 12],
        "opp_dreb": [33, 35, 31, 36, 32, 34, 33, 35, 30, 33],
    })


class TestDeriveFourFactors:
    def test_all_columns_added(self, sample_box_df):
        result = derive_four_factors(sample_box_df)
        assert "efg_pct" in result.columns
        assert "tov_pct" in result.columns
        assert "oreb_pct" in result.columns
        assert "ftr" in result.columns

    def test_efg_formula(self, sample_box_df):
        """eFG% = (FGM + 0.5 * FG3M) / FGA"""
        result = derive_four_factors(sample_box_df)
        row = result.iloc[0]
        expected = (40 + 0.5 * 12) / 88
        assert abs(row["efg_pct"] - expected) < 1e-6

    def test_tov_formula(self, sample_box_df):
        """TOV% = TOV / (FGA + 0.44 * FTA + TOV)"""
        result = derive_four_factors(sample_box_df)
        row = result.iloc[0]
        expected = 12 / (88 + 0.44 * 22 + 12)
        assert abs(row["tov_pct"] - expected) < 1e-6

    def test_oreb_formula(self, sample_box_df):
        """ORB% = OREB / (OREB + opp_DREB)"""
        result = derive_four_factors(sample_box_df)
        row = result.iloc[0]
        expected = 10 / (10 + 33)
        assert abs(row["oreb_pct"] - expected) < 1e-6

    def test_ftr_formula(self, sample_box_df):
        """FTr = FTA / FGA"""
        result = derive_four_factors(sample_box_df)
        row = result.iloc[0]
        expected = 22 / 88
        assert abs(row["ftr"] - expected) < 1e-6

    def test_does_not_modify_input(self, sample_box_df):
        original_cols = list(sample_box_df.columns)
        derive_four_factors(sample_box_df)
        assert list(sample_box_df.columns) == original_cols


class TestApplyEWMA:
    def test_ewma_columns_added(self, sample_box_df):
        df = derive_four_factors(sample_box_df)
        result = apply_ewma(df, halflife=5)
        assert "ewma_efg_pct" in result.columns
        assert "ewma_tov_pct" in result.columns

    def test_ewma_min_periods(self, sample_box_df):
        """First 2 rows should be NaN with min_periods=3."""
        df = derive_four_factors(sample_box_df)
        result = apply_ewma(df, halflife=5)
        assert pd.isna(result.iloc[0]["ewma_efg_pct"])
        assert pd.isna(result.iloc[1]["ewma_efg_pct"])
        assert pd.notna(result.iloc[2]["ewma_efg_pct"])


class TestComputeCurrentEWMA:
    def test_returns_latest_values(self, sample_box_df):
        result = compute_current_ewma(sample_box_df)
        assert "ewma_efg_pct" in result
        assert result["ewma_efg_pct"] is not None

    def test_empty_dataframe(self):
        result = compute_current_ewma(pd.DataFrame())
        assert result["ewma_efg_pct"] is None
        assert result["ewma_tov_pct"] is None


class TestComputeEWMASeries:
    def test_compute_ewma_series_matches_current_ewma_at_each_point(self, sample_box_df):
        """The vectorized bulk path must produce identical values to the live path.

        For each row N, compute_ewma_series(full_df)[N] should match
        compute_current_ewma(df.iloc[:N+1]) — proving the .shift(1)
        vectorized approach and the per-game recompute agree exactly.
        """
        halflife = 10  # Must match get_settings().ewma_half_life used by compute_current_ewma
        series_result = compute_ewma_series(sample_box_df, halflife=halflife)

        ewma_keys = ["ewma_efg_pct", "ewma_tov_pct", "ewma_oreb_pct", "ewma_ftr"]

        # Sort the input the same way compute_ewma_series does internally
        sorted_df = sample_box_df.sort_values("game_date").reset_index(drop=True)

        for n in range(len(sorted_df)):
            # The live path: take the first N+1 rows, compute, get the last value.
            # This simulates what compute_current_ewma sees when called for game N:
            # all box scores up to and including game N.
            # But the FEATURE for game N should use only games BEFORE N.
            # compute_current_ewma(df[:N+1]) returns the EWMA *including* game N.
            # compute_ewma_series uses .shift(1), so row N gets the EWMA from
            # games 0..N-1, which equals compute_current_ewma(df[:N]).
            if n == 0:
                # Row 0 in the series should be NaN (no prior games)
                for key in ewma_keys:
                    assert pd.isna(series_result.iloc[0][key]) or series_result.iloc[0][key] is None
                continue

            live_result = compute_current_ewma(sorted_df.iloc[:n])

            for key in ewma_keys:
                series_val = series_result.iloc[n][key]
                live_val = live_result[key]

                # Both None (insufficient history) or both equal floats
                if live_val is None:
                    assert pd.isna(series_val) or series_val is None, (
                        f"Row {n}, {key}: live=None but series={series_val}"
                    )
                else:
                    assert not pd.isna(series_val), (
                        f"Row {n}, {key}: live={live_val} but series is NaN"
                    )
                    assert series_val == pytest.approx(live_val, abs=1e-10), (
                        f"Row {n}, {key}: live={live_val} vs series={series_val}"
                    )

