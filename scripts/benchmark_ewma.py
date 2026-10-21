"""Benchmark: O(N²) per-game recompute vs O(N) vectorized compute_ewma_series.

Simulates one team's 82-game season of synthetic box score data and
times the old approach (call compute_current_ewma for each game,
re-slicing the DF every time) vs the new approach (call
compute_ewma_series once on the full DF).
"""

import time

import pandas as pd
import numpy as np

from src.features.four_factors import compute_current_ewma, compute_ewma_series


def make_synthetic_season(n_games: int = 82) -> pd.DataFrame:
    """Generate a realistic-looking 82-game box score DataFrame."""
    rng = np.random.default_rng(42)
    return pd.DataFrame({
        "game_id": [f"002240{i:04d}" for i in range(n_games)],
        "game_date": pd.date_range("2024-10-22", periods=n_games, freq="2D"),
        "fgm": rng.integers(32, 48, size=n_games),
        "fga": rng.integers(80, 100, size=n_games),
        "fg3m": rng.integers(8, 20, size=n_games),
        "ftm": rng.integers(10, 28, size=n_games),
        "fta": rng.integers(14, 34, size=n_games),
        "oreb": rng.integers(6, 16, size=n_games),
        "tov": rng.integers(8, 18, size=n_games),
        "opp_dreb": rng.integers(28, 40, size=n_games),
    })


def benchmark_old(df: pd.DataFrame, iterations: int = 3) -> float:
    """Old approach: for each game N, call compute_current_ewma(df[:N])."""
    sorted_df = df.sort_values("game_date").reset_index(drop=True)
    times = []
    for _ in range(iterations):
        start = time.perf_counter()
        for n in range(1, len(sorted_df) + 1):
            compute_current_ewma(sorted_df.iloc[:n])
        elapsed = time.perf_counter() - start
        times.append(elapsed)
    return min(times)


def benchmark_new(df: pd.DataFrame, iterations: int = 3) -> float:
    """New approach: call compute_ewma_series(df) once."""
    times = []
    for _ in range(iterations):
        start = time.perf_counter()
        compute_ewma_series(df)
        elapsed = time.perf_counter() - start
        times.append(elapsed)
    return min(times)


if __name__ == "__main__":
    df = make_synthetic_season(82)

    print(f"Synthetic season: {len(df)} games")
    print()

    old_time = benchmark_old(df)
    print(f"OLD (per-game recompute, 82 calls): {old_time:.4f}s")

    new_time = benchmark_new(df)
    print(f"NEW (vectorized, 1 call):            {new_time:.4f}s")

    print()
    speedup = old_time / new_time
    print(f"Speedup: {speedup:.1f}x faster")
    print(f"Wall-clock saved per team: {old_time - new_time:.4f}s")
    print(f"Projected 30-team savings: {(old_time - new_time) * 30:.2f}s")
