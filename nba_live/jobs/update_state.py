"""File-based incremental feature state update (Phase 0 Hardened).

Finds newly finalized games in the archive (box score + play-by-play,
including *_backfill and *_forced copies), sorts them chronologically,
and incrementally updates Glicko ratings and Four Factors EWMA.

Features:
- Idempotent: tracks applied_game_ids inside the snapshot.
- Atomic write: writes to temp file and renames.
- Dated backup: keeps a dated copy of previous snapshots.
- Accurate rest_days: tracks last_game_date per team.
"""

from __future__ import annotations

import glob
import gzip
import json
import logging
import os
import shutil
from datetime import date, datetime, timezone
from typing import Any

import pandas as pd

from nba_live.config import get_live_settings
from src.features.four_factors import derive_four_factors
from src.ratings.glicko2 import GlickoRating, update_rating

logger = logging.getLogger(__name__)


def _find_finalized_games_in_archive(archive_dir: str) -> list[dict[str, Any]]:
    """Scan archive for completed games that have final box scores and play-by-play."""
    pattern = os.path.join(archive_dir, "*", "*", "boxscore", "*.json.gz")
    bs_files = glob.glob(pattern)

    games_by_id: dict[str, dict[str, Any]] = {}

    for fpath in bs_files:
        # Expected path: archive/{date}/{game_id}/boxscore/{filename}.json.gz
        parts = os.path.normpath(fpath).split(os.sep)
        try:
            bs_idx = parts.index("boxscore")
            game_date = parts[bs_idx - 2]
            game_id = parts[bs_idx - 1]
        except (ValueError, IndexError):
            continue

        # Check if play-by-play exists for this game
        pbp_dir = os.path.join(archive_dir, game_date, game_id, "playbyplay")
        pbp_files = glob.glob(os.path.join(pbp_dir, "*.json.gz"))
        if not pbp_files:
            continue

        # Read boxscore to verify final status
        try:
            with gzip.open(fpath, "rt", encoding="utf-8") as f:
                bs_data = json.load(f)
            g = bs_data.get("game", {})
            status = g.get("gameStatus")
            status_text = str(g.get("gameStatusText", ""))
            is_final = status == 3 or "Final" in status_text

            if not is_final:
                continue

            game_time_utc = g.get("gameTimeUTC") or f"{game_date}T00:00:00Z"
            # Keep latest boxscore file per game_id
            if game_id not in games_by_id or fpath > games_by_id[game_id]["boxscore_path"]:
                games_by_id[game_id] = {
                    "game_id": game_id,
                    "game_date": game_date,
                    "game_time_utc": game_time_utc,
                    "boxscore_path": fpath,
                    "boxscore_data": bs_data,
                }
        except Exception as exc:
            logger.warning("failed_to_read_archive file=%s exc=%s", fpath, exc)

    # Sort chronologically by game_date, game_time_utc, game_id
    sorted_games = sorted(
        games_by_id.values(),
        key=lambda x: (x["game_date"], x["game_time_utc"], x["game_id"]),
    )
    return sorted_games


def update_feature_state(
    state_path: str = "data/feature_state.json",
    archive_dir: str | None = None,
) -> dict[str, Any]:
    """Incrementally apply finalized games from archive to feature state.

    Returns the updated feature state dict.
    """
    settings = get_live_settings()
    archive_dir = archive_dir or settings.archive_dir

    if not os.path.exists(state_path):
        from scripts.export_feature_state import export_feature_state
        export_feature_state(output_path=state_path)

    with open(state_path, "r", encoding="utf-8") as f:
        state = json.load(f)

    applied_game_ids = set(state.get("applied_game_ids", []))
    teams = state.get("teams", {})

    final_games = _find_finalized_games_in_archive(archive_dir)
    unapplied_games = [g for g in final_games if g["game_id"] not in applied_game_ids]

    if not unapplied_games:
        logger.info(
            "update_state_noop unapplied=0 total_applied=%d as_of=%s",
            len(applied_game_ids),
            state.get("as_of_date"),
        )
        return state

    logger.info("update_state_starting applying=%d games", len(unapplied_games))

    # Keep a dated backup of previous snapshot before modifying
    backup_dir = os.path.join(os.path.dirname(state_path) or ".", "backups")
    os.makedirs(backup_dir, exist_ok=True)
    prev_ts = state.get("exported_at", datetime.now(timezone.utc).isoformat()).replace(":", "-")
    backup_path = os.path.join(backup_dir, f"feature_state_{prev_ts}.json")
    try:
        shutil.copy2(state_path, backup_path)
    except Exception as exc:
        logger.warning("backup_failed exc=%s", exc)

    # Halflife and alpha for Four Factors EWMA (halflife=15 games)
    halflife = 15.0
    alpha = 1.0 - 0.5 ** (1.0 / halflife)

    last_game_id = state.get("as_of_game_id")
    last_game_date = state.get("as_of_date", "2026-10-20")

    for ginfo in unapplied_games:
        gid = ginfo["game_id"]
        gdate = ginfo["game_date"]
        bs_data = ginfo["boxscore_data"]
        game = bs_data.get("game", {})

        ht = game.get("homeTeam", {})
        at = game.get("awayTeam", {})
        h_tricode = ht.get("teamTricode")
        a_tricode = at.get("teamTricode")

        if not h_tricode or not a_tricode:
            continue

        h_score = ht.get("score", 0)
        a_score = at.get("score", 0)
        h_won = 1.0 if h_score > a_score else 0.0

        # Ensure team entries exist
        if h_tricode not in teams:
            teams[h_tricode] = {
                "glicko_rating": 1500.0, "glicko_rd": 85.0, "glicko_vol": 0.06,
                "last_game_date": gdate, "ewma_efg_pct": 0.535, "ewma_tov_pct": 0.130,
                "ewma_oreb_pct": 0.275, "ewma_ftr": 0.210,
            }
        if a_tricode not in teams:
            teams[a_tricode] = {
                "glicko_rating": 1500.0, "glicko_rd": 85.0, "glicko_vol": 0.06,
                "last_game_date": gdate, "ewma_efg_pct": 0.535, "ewma_tov_pct": 0.130,
                "ewma_oreb_pct": 0.275, "ewma_ftr": 0.210,
            }

        h_stat = teams[h_tricode]
        a_stat = teams[a_tricode]

        # 1. Glicko update
        r_h = GlickoRating(
            rating=float(h_stat["glicko_rating"]),
            rd=float(h_stat.get("glicko_rd", 85.0)),
            vol=float(h_stat.get("glicko_vol", 0.06)),
        )
        r_a = GlickoRating(
            rating=float(a_stat["glicko_rating"]),
            rd=float(a_stat.get("glicko_rd", 85.0)),
            vol=float(a_stat.get("glicko_vol", 0.06)),
        )
        new_h = update_rating(r_h, [r_a], [h_won])
        new_a = update_rating(r_a, [r_h], [1.0 - h_won])

        h_stat["glicko_rating"] = round(new_h.rating, 3)
        h_stat["glicko_rd"] = round(new_h.rd, 3)
        h_stat["glicko_vol"] = round(new_h.vol, 6)

        a_stat["glicko_rating"] = round(new_a.rating, 3)
        a_stat["glicko_rd"] = round(new_a.rd, 3)
        a_stat["glicko_vol"] = round(new_a.vol, 6)

        # 2. Four Factors EWMA update
        hs = ht.get("statistics", {})
        as_ = at.get("statistics", {})
        try:
            h_box = {
                "fgm": hs.get("fieldGoalsMade", 0),
                "fga": hs.get("fieldGoalsAttempted", 1),
                "fg3m": hs.get("threePointersMade", 0),
                "ftm": hs.get("freeThrowsMade", 0),
                "fta": hs.get("freeThrowsAttempted", 0),
                "oreb": hs.get("reboundsOffensive", 0),
                "dreb": hs.get("reboundsDefensive", 0),
                "tov": hs.get("turnoversTotal", 0),
                "opp_dreb": as_.get("reboundsDefensive", 0),
            }
            a_box = {
                "fgm": as_.get("fieldGoalsMade", 0),
                "fga": as_.get("fieldGoalsAttempted", 1),
                "fg3m": as_.get("threePointersMade", 0),
                "ftm": as_.get("freeThrowsMade", 0),
                "fta": as_.get("freeThrowsAttempted", 0),
                "oreb": as_.get("reboundsOffensive", 0),
                "dreb": as_.get("reboundsDefensive", 0),
                "tov": as_.get("turnoversTotal", 0),
                "opp_dreb": hs.get("reboundsDefensive", 0),
            }
            h_df = derive_four_factors(pd.DataFrame([h_box]))
            a_df = derive_four_factors(pd.DataFrame([a_box]))
            h_factors = h_df.iloc[0]
            a_factors = a_df.iloc[0]

            for col in ["efg_pct", "tov_pct", "oreb_pct", "ftr"]:
                key = f"ewma_{col}"
                old_h = float(h_stat.get(key, 0.5))
                old_a = float(a_stat.get(key, 0.5))
                h_stat[key] = round(alpha * float(h_factors[col]) + (1.0 - alpha) * old_h, 6)
                a_stat[key] = round(alpha * float(a_factors[col]) + (1.0 - alpha) * old_a, 6)
        except Exception as exc:
            logger.warning("ewma_update_failed game_id=%s exc=%s", gid, exc)

        # 3. Update last game date
        h_stat["last_game_date"] = gdate
        a_stat["last_game_date"] = gdate

        applied_game_ids.add(gid)
        last_game_id = gid
        last_game_date = gdate
        logger.info(
            "game_state_applied game_id=%s date=%s %s(%.1f) vs %s(%.1f)",
            gid, gdate, h_tricode, new_h.rating, a_tricode, new_a.rating,
        )

    # 2026-27 games applied (game IDs starting with 00226)
    n_2026_applied = len([gid for gid in applied_game_ids if gid.startswith("00226")])

    state["as_of_date"] = last_game_date
    state["as_of_game_id"] = last_game_id
    state["applied_game_ids"] = sorted(applied_game_ids)
    state["n_games_applied_this_season"] = n_2026_applied
    state["updated_at"] = datetime.now(timezone.utc).isoformat()

    # Atomic write via tempfile + replace
    temp_path = f"{state_path}.tmp"
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
        f.flush()
        os.fsync(f.fileno())

    os.replace(temp_path, state_path)

    logger.info(
        "feature_state_updated as_of_date=%s as_of_game=%s n_games_2026=%d",
        last_game_date, last_game_id, n_2026_applied,
    )
    return state
