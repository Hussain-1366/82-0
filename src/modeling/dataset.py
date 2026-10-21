"""Dataset construction for M1 model training.

Queries ``team_game_features`` to produce a game-level DataFrame from the
home team's perspective, with differential features (home − away), absolute
Glicko ratings, rest days, and an ``is_early_season`` flag.

**Lookahead invariant**: Every row pulled for training uses feature values
stored in ``team_game_features`` which were computed from box scores dated
strictly before ``game_date``. This is enforced at write-time by the
pipeline's ``game_date < :as_of_date`` guard (see ``_pull_box_scores`` in
``src/features/builder.py``). This module does not re-enforce that guard at
read time — instead it asserts it via spot-check using
``assert_no_lookahead()``.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

import pandas as pd
import structlog
from sqlalchemy import text

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = structlog.get_logger()

# Columns used as model inputs (the X matrix)
FEATURE_COLUMNS = [
    "delta_glicko_rating",
    "delta_ewma_efg",
    "delta_ewma_tov",
    "delta_ewma_oreb",
    "delta_ewma_ftr",
    "home_glicko_rating",
    "away_glicko_rating",
    "home_rest_days",
    "away_rest_days",
]

# Classification target
TARGET_COLUMN = "home_won"

# Metadata columns (for fold construction, audit, NOT model input)
META_COLUMNS = ["game_id", "game_date", "season", "is_home", "is_early_season"]

# Number of games at the start of each team's season considered "early"
EARLY_SEASON_GAMES = 10


def load_training_dataset(session: Session) -> pd.DataFrame:
    """Load the full training dataset from team_game_features.

    Returns one row per game (from the home team's perspective). Each row
    contains:
    - Differential features (home − away)
    - Absolute home/away Glicko ratings
    - Rest days for both sides
    - ``is_early_season`` flag (True if either team has played < 10 games
      in this season up to this point)
    - ``home_won`` (1/0 target)
    - ``season``, ``game_id``, ``game_date`` (metadata, not model input)

    Only games with status='final' and non-NULL labels (``won``) are
    included. Games where either team has NULL EWMA values are excluded
    (these are the very first games of a season before min_periods is met).

    Returns:
        DataFrame with FEATURE_COLUMNS + TARGET_COLUMN + META_COLUMNS.
    """
    # Pull home-team rows with their stored opponent features.
    # The team_game_features table already stores both sides' features
    # per row, so the home team's row has everything we need.
    query = text("""
        SELECT
            tgf.game_id,
            tgf.game_date,
            g.season,
            g.home_score,
            g.away_score,
            go.spread_close,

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

            -- Identity (needed for naive baseline computation, not a model feature)
            tgf.is_home,

            -- Target
            CASE WHEN tgf.won = true THEN 1 ELSE 0 END AS home_won

        FROM team_game_features tgf
        JOIN games g ON g.game_id = tgf.game_id
        LEFT JOIN game_odds go ON g.game_id = go.game_id

        WHERE
            tgf.is_home = true
            AND g.status = 'final'
            AND tgf.won IS NOT NULL
            -- Exclude rows where EWMA hasn't stabilized yet (NULLs)
            AND tgf.ewma_efg_pct IS NOT NULL
            AND tgf.opp_ewma_efg_pct IS NOT NULL

        ORDER BY tgf.game_date ASC, tgf.game_id ASC
    """)

    result = session.execute(query)
    rows = result.fetchall()
    columns = list(result.keys())

    df = pd.DataFrame(rows, columns=columns)

    if df.empty:
        logger.warning("empty_training_dataset")
        return df

    # Cast numeric columns from Decimal to float
    numeric_cols = FEATURE_COLUMNS + [TARGET_COLUMN]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    # Add is_early_season flag.
    # A game is "early season" if either team (home or away) has played
    # fewer than EARLY_SEASON_GAMES in this season before this game.
    # We compute each home team's game number within the season.
    df["is_early_season"] = _compute_early_season_flag(session, df)

    logger.info(
        "training_dataset_loaded",
        rows=len(df),
        seasons=sorted(df["season"].unique().tolist()),
        early_season_pct=f"{df['is_early_season'].mean():.1%}",
    )

    return df


def _compute_early_season_flag(session: Session, df: pd.DataFrame) -> pd.Series:
    """Compute is_early_season for each row.

    A game is flagged as early-season if EITHER the home or away team
    has played fewer than EARLY_SEASON_GAMES completed games in this
    season prior to this game_date.

    We query team_game_features to count each team's games within a
    season up to each date.
    """
    # Pull game counts per team per season (cumulative) from the DB.
    # For each (game_id, team_id) in team_game_features where is_home=True,
    # count how many games that team has in this season before game_date.
    query = text("""
        WITH game_numbers AS (
            SELECT
                tgf.game_id,
                tgf.team_id,
                g.season,
                ROW_NUMBER() OVER (
                    PARTITION BY tgf.team_id, g.season
                    ORDER BY tgf.game_date ASC, tgf.game_id ASC
                ) AS team_game_num
            FROM team_game_features tgf
            JOIN games g ON g.game_id = tgf.game_id
            WHERE g.status = 'final'
        )
        SELECT
            h.game_id,
            h.team_game_num AS home_game_num,
            a.team_game_num AS away_game_num
        FROM game_numbers h
        JOIN team_game_features tgf ON tgf.game_id = h.game_id AND tgf.team_id = h.team_id
        JOIN game_numbers a ON a.game_id = h.game_id AND a.team_id != h.team_id
        WHERE tgf.is_home = true
    """)

    result = session.execute(query)
    game_nums = pd.DataFrame(result.fetchall(), columns=list(result.keys()))

    if game_nums.empty:
        return pd.Series([False] * len(df), index=df.index)

    # Merge on game_id
    merged = df[["game_id"]].merge(game_nums, on="game_id", how="left")

    return (
        (merged["home_game_num"] <= EARLY_SEASON_GAMES)
        | (merged["away_game_num"] <= EARLY_SEASON_GAMES)
    ).values


def assert_no_lookahead(
    df: pd.DataFrame,
    session: Session,
    n_samples: int = 50,
) -> None:
    """Spot-check that no training row uses future data.

    Samples ``n_samples`` random rows from ``df``. For each one, it independently
    re-derives BOTH the home team and away team's Glicko rating and all four EWMA
    values from raw box scores and rating history using a strict 
    ``game_date < target_date`` guard. It asserts that the re-derived values match
    the stored values exactly.
    """
    from src.config import get_settings
    
    if df.empty:
        return

    sample_size = min(n_samples, len(df))
    sample_indices = random.sample(range(len(df)), sample_size)
    violations = []
    
    settings = get_settings()
    halflife = settings.ewma_half_life
    alpha = 1 - 0.5 ** (1 / halflife)
    
    def manual_ewma(values):
        if len(values) < 3:
            return None
        weighted_sum = 0.0
        weight_total = 0.0
        for i, x in enumerate(reversed(values)):
            w = (1 - alpha) ** i
            weighted_sum += w * x
            weight_total += w
        return weighted_sum / weight_total

    for idx in sample_indices:
        row = df.iloc[idx]
        game_id = row["game_id"]
        target_date = row["game_date"]

        # Get both home and away team IDs
        team_query = text("""
            SELECT team_id, is_home FROM team_game_features
            WHERE game_id = :game_id
        """)
        team_results = session.execute(team_query, {"game_id": game_id}).fetchall()
        
        for team_id, is_home in team_results:
            prefix = "home" if is_home else "away"
            
            # 1. Check Glicko Rating
            glicko_query = text("""
                SELECT rating
                FROM rating_history
                WHERE team_id = :team_id AND game_date < :target_date
                ORDER BY game_date DESC
                LIMIT 1
            """)
            glicko_res = session.execute(
                glicko_query, {"team_id": team_id, "target_date": target_date}
            ).fetchone()
            
            expected_glicko = float(glicko_res[0]) if glicko_res else 1500.0
            
            stored_glicko_col = "home_glicko_rating" if is_home else "away_glicko_rating"
            stored_glicko = float(row[stored_glicko_col])
            
            if abs(expected_glicko - stored_glicko) > 0.001:
                violations.append(
                    f"[{game_id} {prefix}] Glicko mismatch: derived {expected_glicko} vs stored {stored_glicko}"
                )

            # 2. Check all four EWMA factors
            box_query = text("""
                SELECT g.game_date, tb.fgm, tb.fga, tb.fg3m, tb.ftm, tb.fta,
                       tb.oreb, tb.tov, opp.dreb AS opp_dreb
                FROM team_box_scores tb
                JOIN games g ON g.game_id = tb.game_id
                JOIN team_box_scores opp ON opp.game_id = tb.game_id AND opp.team_id != tb.team_id
                WHERE tb.team_id = :team_id AND g.game_date < :target_date AND g.status = 'final'
                ORDER BY g.game_date ASC
            """)
            box_rows = session.execute(
                box_query, {"team_id": team_id, "target_date": target_date}
            ).fetchall()

            if len(box_rows) < 3:
                violations.append(f"[{game_id} {prefix}] EWMA expected >= 3 prior games, found {len(box_rows)}")
                continue

            efg, tov_pct, oreb_pct, ftr = [], [], [], []
            for r in box_rows:
                e = float((r.fgm + 0.5 * r.fg3m) / r.fga)
                t = float(r.tov / (r.fga + 0.44 * r.fta + r.tov))
                o = float(r.oreb / (r.oreb + r.opp_dreb))
                f = float(r.fta / r.fga)
                efg.append(e); tov_pct.append(t); oreb_pct.append(o); ftr.append(f)
                
            # Fetch absolute stored EWMA values from DB (since df only has diffs)
            stored_query = text("""
                SELECT ewma_efg_pct, ewma_tov_pct, ewma_oreb_pct, ewma_ftr
                FROM team_game_features
                WHERE game_id = :game_id AND team_id = :team_id
            """)
            stored_res = session.execute(
                stored_query, {"game_id": game_id, "team_id": team_id}
            ).fetchone()
            
            for label, expected, stored_val in [
                ("efg_pct", manual_ewma(efg), float(stored_res[0])),
                ("tov_pct", manual_ewma(tov_pct), float(stored_res[1])),
                ("oreb_pct", manual_ewma(oreb_pct), float(stored_res[2])),
                ("ftr", manual_ewma(ftr), float(stored_res[3])),
            ]:
                if abs(expected - stored_val) > 0.001:
                    violations.append(
                        f"[{game_id} {prefix}] {label} mismatch: derived {expected:.6f} vs stored {stored_val:.6f}"
                    )

    if violations:
        raise AssertionError(
            f"Lookahead violations found in {len(violations)} / {sample_size} "
            f"sampled rows:\n" + "\n".join(violations)
        )

    logger.info(
        "lookahead_check_passed",
        samples_checked=sample_size,
        violations=0,
    )
