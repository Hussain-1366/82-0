"""Backfill missed games for a specific date.

Fetches final box score and play-by-play for completed games and writes
them to the archive with backfill markers and SHA-256 deduplication.
"""

from __future__ import annotations

import asyncio
import datetime
import logging
from typing import Any
from zoneinfo import ZoneInfo

from nba_live.archive import archive_payload
from nba_live.http import get_client
from nba_live.sources.nba_cdn import (
    fetch_boxscore_with_status,
    fetch_playbyplay_with_status,
    fetch_schedule,
    fetch_scoreboard,
)

logger = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")


async def run_backfill(date_str: str) -> dict[str, Any]:
    """Discover games for date_str and backfill final box scores and play-by-play.

    Args:
        date_str: Date string in YYYY-MM-DD format (ET calendar date).

    Returns:
        Summary dict of processed games and archives saved.
    """
    logger.info("Starting backfill for date: %s", date_str)
    print(f"\n==========================================")
    print(f"NBA Live Backfill — Date: {date_str} (ET)")
    print(f"==========================================")

    # Convert YYYY-MM-DD to schedule format: MM/DD/YYYY
    dt = datetime.datetime.strptime(date_str, "%Y-%m-%d")
    schedule_date_prefix = dt.strftime("%m/%d/%Y")

    games_dict: dict[str, dict[str, Any]] = {}

    async with get_client() as client:
        # 1. Check Scoreboard
        sb = await fetch_scoreboard(client)
        if sb and "scoreboard" in sb:
            sb_date = sb["scoreboard"].get("gameDate")
            sb_games = sb["scoreboard"].get("games", [])
            logger.info("Scoreboard gameDate: %s, games: %d", sb_date, len(sb_games))
            if sb_date == date_str:
                for g in sb_games:
                    gid = g.get("gameId")
                    if gid:
                        games_dict[gid] = g

        # 2. Check Schedule
        sched = await fetch_schedule(client)
        if sched and "leagueSchedule" in sched:
            game_dates = sched["leagueSchedule"].get("gameDates", [])
            for gd in game_dates:
                actual_date = gd.get("gameDate", "")
                if actual_date.startswith(schedule_date_prefix):
                    for g in gd.get("games", []):
                        gid = g.get("gameId")
                        if gid and gid not in games_dict:
                            games_dict[gid] = g

        if not games_dict:
            print(f"No games found on scoreboard or schedule for {date_str}.")
            return {"date": date_str, "games_found": 0, "saved": []}

        print(f"Found {len(games_dict)} games for {date_str}.\n")

        saved_archives = []
        skipped_archives = []
        not_available_games = []

        for gid, g in sorted(games_dict.items()):
            away = g.get("awayTeam", {}).get("teamTricode") or g.get("awayTeam", {}).get("teamName", "AWAY")
            home = g.get("homeTeam", {}).get("teamTricode") or g.get("homeTeam", {}).get("teamName", "HOME")
            status_code = g.get("gameStatus")
            status_text = g.get("gameStatusText", "")
            is_final = status_code == 3 or "Final" in str(status_text)

            print(f"* Game {gid}: {away} @ {home} | Status: {status_code} ({status_text})")

            if is_final:
                # Fetch Boxscore
                bs_status, bs_data = await fetch_boxscore_with_status(client, gid)
                if bs_status == 200 and bs_data:
                    written, sha = archive_payload(
                        bs_data,
                        game_id=gid,
                        endpoint="boxscore",
                        game_date=date_str,
                        backfill=True,
                    )
                    status_str = f"SAVED (sha={sha[:8]})" if written else f"SKIPPED (identical hash exists: {sha[:8]})"
                    print(f"  +-- Boxscore:      [HTTP {bs_status}] {status_str}")
                    if written:
                        saved_archives.append(f"{gid}/boxscore")
                    else:
                        skipped_archives.append(f"{gid}/boxscore")
                else:
                    print(f"  +-- Boxscore:      [HTTP {bs_status}] UNAVAILABLE")
                    not_available_games.append((gid, "boxscore", bs_status))

                # Fetch Play-by-Play
                pbp_status, pbp_data = await fetch_playbyplay_with_status(client, gid)
                if pbp_status == 200 and pbp_data:
                    written, sha = archive_payload(
                        pbp_data,
                        game_id=gid,
                        endpoint="playbyplay",
                        game_date=date_str,
                        backfill=True,
                    )
                    status_str = f"SAVED (sha={sha[:8]})" if written else f"SKIPPED (identical hash exists: {sha[:8]})"
                    print(f"  +-- Play-by-Play:  [HTTP {pbp_status}] {status_str}")
                    if written:
                        saved_archives.append(f"{gid}/playbyplay")
                    else:
                        skipped_archives.append(f"{gid}/playbyplay")
                else:
                    print(f"  +-- Play-by-Play:  [HTTP {pbp_status}] UNAVAILABLE")
                    not_available_games.append((gid, "playbyplay", pbp_status))
            else:
                # Check HTTP status for non-final game
                bs_status, _ = await fetch_boxscore_with_status(client, gid)
                pbp_status, _ = await fetch_playbyplay_with_status(client, gid)
                print(f"  +-- Game not final. HTTP status: boxscore={bs_status}, playbyplay={pbp_status}")
                not_available_games.append((gid, "not_final", bs_status))

        print(f"\nBackfill Summary for {date_str}:")
        print(f"  - Total Games Discovered: {len(games_dict)}")
        print(f"  - Archives Saved:         {len(saved_archives)} ({', '.join(saved_archives) if saved_archives else 'none'})")
        print(f"  - Archives Skipped (Dup): {len(skipped_archives)} ({', '.join(skipped_archives) if skipped_archives else 'none'})")
        if not_available_games:
            print(f"  - Unavailable / Not Final Statuses:")
            for item in not_available_games:
                print(f"      Game {item[0]} {item[1]}: HTTP {item[2]}")

        return {
            "date": date_str,
            "games_found": len(games_dict),
            "saved": saved_archives,
            "skipped": skipped_archives,
            "not_available": not_available_games,
        }
