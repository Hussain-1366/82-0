"""Status command for nba_live pipeline (Task 5).

Displays:
- Tonight's 11 scheduled games with tip times and matchup.
- Live pipeline state and prediction freeze status.
- Last fetch age per endpoint.
- Current feature state snapshot status.
"""

from __future__ import annotations

import asyncio
import glob
import json
import os
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from nba_live.alerts import last_heartbeat_age
from nba_live.config import get_live_settings
from nba_live.http import get_client
from nba_live.jobs.pregame_predict import find_existing_prediction, load_feature_state
from nba_live.sources.nba_cdn import fetch_scoreboard

ET = ZoneInfo("America/New_York")


def _format_age(seconds: float | None) -> str:
    if seconds is None:
        return "Never"
    if seconds < 60:
        return f"{int(seconds)}s ago"
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{minutes}m {secs}s ago"


def _get_archive_endpoint_age(endpoint: str, archive_dir: str) -> float | None:
    """Find age in seconds of latest file modified under archive_dir for an endpoint."""
    pattern = os.path.join(archive_dir, "*", "*", endpoint, "*.json.gz")
    files = glob.glob(pattern)
    if not files:
        # Also check scoreboard sentinel
        sb_pattern = os.path.join(archive_dir, "*", "__scoreboard__", endpoint, "*.json.gz")
        files = glob.glob(sb_pattern)
    if not files:
        return None
    latest_mtime = max(os.path.getmtime(f) for f in files)
    return time.time() - latest_mtime


async def show_status() -> None:
    settings = get_live_settings()
    now_utc = datetime.now(timezone.utc)
    now_et = now_utc.astimezone(ET)

    print("\n" + "=" * 76)
    print("                      NBA LIVE PIPELINE -- STATUS                     ")
    print("=" * 76)
    print(f"Current Time (ET) : {now_et.strftime('%Y-%m-%d %I:%M:%S %p ET')}")
    print(f"Current Time (UTC): {now_utc.strftime('%Y-%m-%d %H:%M:%SZ')}")

    # 1. Feature State Snapshot
    try:
        f_state = load_feature_state(reload=True)
        as_of_date = f_state.get("as_of_date", "unknown")
        as_of_game = f_state.get("as_of_game_id", "unknown")
        n_2026 = f_state.get("n_games_applied_this_season", 0)
        total_applied = len(f_state.get("applied_game_ids", []))
        print(f"\n[Feature State Snapshot]")
        print(f"  As of Date:                  {as_of_date}")
        print(f"  As of Game ID:               {as_of_game}")
        print(f"  2026-27 Games Applied:       {n_2026}")
        print(f"  Total Games Applied:         {total_applied}")
    except Exception as exc:
        print(f"\n[Feature State Snapshot] Error: {exc}")

    # 2. Endpoint Freshness
    print(f"\n[Endpoint Freshness]")
    sb_age = last_heartbeat_age("discovery_loop") or _get_archive_endpoint_age("scoreboard", settings.archive_dir)
    bs_age = _get_archive_endpoint_age("boxscore", settings.archive_dir)
    pbp_age = _get_archive_endpoint_age("playbyplay", settings.archive_dir)

    print(f"  Scoreboard Poller:           {_format_age(sb_age)}")
    print(f"  Box Score Archives:          {_format_age(bs_age)}")
    print(f"  Play-by-Play Archives:       {_format_age(pbp_age)}")

    # 3. Tonight's Games
    print(f"\n[Tonight's Schedule & Live Game States]")
    print(f"{'Game ID':<12} {'Matchup':<13} {'Scheduled Tip':<18} {'Status':<15} {'Prediction Status'}")
    print("-" * 76)

    games: list[dict] = []
    async with get_client() as client:
        try:
            sb = await fetch_scoreboard(client)
            if sb and "scoreboard" in sb:
                games = sb["scoreboard"].get("games", [])
        except Exception as exc:
            print(f"  Failed to fetch scoreboard: {exc}")

    if not games:
        print("  No games found on scoreboard.")
    else:
        for g in games:
            gid = str(g.get("gameId", ""))
            home = g.get("homeTeam", {}).get("teamTricode", "???")
            away = g.get("awayTeam", {}).get("teamTricode", "???")
            matchup = f"{away} @ {home}"
            status_text = str(g.get("gameStatusText", ""))
            raw_time = g.get("gameTimeUTC")

            tip_str = status_text
            if raw_time:
                try:
                    tip_dt = datetime.fromisoformat(raw_time.replace("Z", "+00:00")).astimezone(ET)
                    tip_str = tip_dt.strftime("%I:%M %p ET")
                except Exception:
                    pass

            # Game status classification
            cdn_status = g.get("gameStatus", 1)
            if cdn_status == 1:
                status_label = "SCHEDULED"
            elif cdn_status == 2:
                status_label = f"LIVE ({status_text.strip()})"
            elif cdn_status == 3:
                status_label = "FINAL"
            else:
                status_label = status_text.strip()

            # Prediction status
            p_t20 = find_existing_prediction(settings.predictions_dir, gid, "pregame_t20")
            p_t5 = find_existing_prediction(settings.predictions_dir, gid, "pregame_t5")
            p_late = find_existing_prediction(settings.predictions_dir, gid, "pregame_late")

            pred_tags = []
            if p_t20:
                pred_tags.append("T-20 [OK]")
            if p_t5:
                pred_tags.append("T-5 [OK]")
            if p_late:
                pred_tags.append("Late [OK]")
            pred_str = ", ".join(pred_tags) if pred_tags else "Pending (T-20)"

            print(f"{gid:<12} {matchup:<13} {tip_str:<18} {status_label:<15} {pred_str}")

    print("=" * 76 + "\n")
