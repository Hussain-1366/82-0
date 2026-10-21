"""NBA CDN live-data fetchers.

All functions accept a live ``httpx.AsyncClient`` and return raw parsed
JSON dicts (or ``None`` if the resource is unavailable).

**Field names are NOT assumed — they are verified against real payloads.**
See ``tests/fixtures/`` for the canonical example responses.

URLs (§6):
  - Scoreboard : {base}/static/json/liveData/scoreboard/todaysScoreboard_00.json
  - Box score  : {base}/static/json/liveData/boxscore/boxscore_{game_id}.json
  - Play-by-play: {base}/static/json/liveData/playbyplay/playbyplay_{game_id}.json
  - Schedule   : {base}/static/json/staticData/scheduleLeagueV2.json
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from nba_live.http import fetch_json, fetch_json_with_status
from nba_live.config import get_live_settings

logger = logging.getLogger(__name__)


def _base() -> str:
    return get_live_settings().nba_cdn_base_url.rstrip("/")


async def fetch_scoreboard(client: httpx.AsyncClient) -> dict[str, Any] | None:
    """Fetch today's scoreboard from the NBA CDN.

    Returns:
        Raw JSON dict (top-level key ``"scoreboard"`` with a ``"games"`` list),
        or ``None`` on failure.
    """
    url = f"{_base()}/static/json/liveData/scoreboard/todaysScoreboard_00.json"
    return await fetch_json(client, url)


async def fetch_boxscore(
    client: httpx.AsyncClient,
    game_id: str,
) -> dict[str, Any] | None:
    """Fetch the live box score for a specific game."""
    url = f"{_base()}/static/json/liveData/boxscore/boxscore_{game_id}.json"
    return await fetch_json(client, url)


async def fetch_boxscore_with_status(
    client: httpx.AsyncClient,
    game_id: str,
) -> tuple[int, dict[str, Any] | None]:
    """Fetch the live box score with HTTP status code."""
    url = f"{_base()}/static/json/liveData/boxscore/boxscore_{game_id}.json"
    return await fetch_json_with_status(client, url)


async def fetch_playbyplay(
    client: httpx.AsyncClient,
    game_id: str,
) -> dict[str, Any] | None:
    """Fetch the live play-by-play for a specific game."""
    url = f"{_base()}/static/json/liveData/playbyplay/playbyplay_{game_id}.json"
    return await fetch_json(client, url)


async def fetch_playbyplay_with_status(
    client: httpx.AsyncClient,
    game_id: str,
) -> tuple[int, dict[str, Any] | None]:
    """Fetch the live play-by-play with HTTP status code."""
    url = f"{_base()}/static/json/liveData/playbyplay/playbyplay_{game_id}.json"
    return await fetch_json_with_status(client, url)


async def fetch_schedule(client: httpx.AsyncClient) -> dict[str, Any] | None:
    """Fetch the full season schedule."""
    url = f"{_base()}/static/json/staticData/scheduleLeagueV2.json"
    return await fetch_json(client, url)

