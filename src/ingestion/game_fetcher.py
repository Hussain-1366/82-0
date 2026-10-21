"""Game fetcher — nba_api wrapper with retry, rate limiting, and caching.

Handles daily incremental fetching of completed games and box scores
from stats.nba.com via the ``nba_api`` package. All responses are cached
in the ``api_cache`` table to avoid redundant requests.

For historical backfill, use ``kaggle_loader.py`` instead.
"""

from __future__ import annotations

import datetime
import json
import time

import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from src.config import get_settings
from src.models.api_cache import ApiCache
from src.models.box_score import TeamBoxScore
from src.models.game import Game

logger = structlog.get_logger()

# Cache TTL: final games don't change, so cache aggressively
CACHE_TTL_HOURS = 20


def _get_cache(session: Session, key: str) -> dict | None:
    """Retrieve a cached API response if it exists and hasn't expired."""
    row = session.get(ApiCache, key)
    if row is None:
        return None

    age_hours = (
        datetime.datetime.now(datetime.timezone.utc) - row.fetched_at.replace(tzinfo=datetime.timezone.utc)
    ).total_seconds() / 3600

    if age_hours > CACHE_TTL_HOURS:
        return None

    return row.payload


def _set_cache(session: Session, key: str, payload: dict) -> None:
    """Store an API response in the cache (upsert)."""
    stmt = pg_insert(ApiCache).values(
        cache_key=key, payload=payload
    ).on_conflict_do_update(
        index_elements=["cache_key"],
        set_={"payload": payload, "fetched_at": datetime.datetime.now(datetime.timezone.utc)},
    )
    session.execute(stmt)


def _rate_limit() -> None:
    """Simple sleep-based rate limiter for nba_api calls."""
    rate = get_settings().nba_api_rate_limit
    if rate > 0:
        time.sleep(1.0 / rate)


def fetch_games_for_date(
    session: Session, target_date: datetime.date
) -> list[dict]:
    """Fetch all completed games for a given date from nba_api.

    Uses caching and retry with exponential backoff. Returns a list of
    dicts with game metadata.

    Args:
        session: Active DB session for cache access.
        target_date: The date to fetch games for.

    Returns:
        List of game dicts from nba_api.
    """
    cache_key = f"games:{target_date.isoformat()}"
    cached = _get_cache(session, cache_key)
    if cached is not None:
        logger.debug("cache_hit", key=cache_key)
        data = cached
    else:
        # Import nba_api here to keep it optional for testing
        from nba_api.stats.endpoints import scoreboardv3

        _rate_limit()

        data = None
        for attempt in range(3):
            try:
                scoreboard = scoreboardv3.ScoreboardV3(
                    game_date=target_date.strftime("%Y-%m-%d"),
                )
                data = scoreboard.get_dict()

                # Cache the full response
                _set_cache(session, cache_key, data)
                session.commit()

                logger.info("games_fetched", date=target_date.isoformat())
                break
            except Exception as e:
                wait = 2**attempt * 5
                logger.warning(
                    "fetch_retry",
                    date=target_date.isoformat(),
                    attempt=attempt + 1,
                    wait=wait,
                    error=str(e),
                )
                time.sleep(wait)

        if data is None:
            logger.error("fetch_failed", date=target_date.isoformat())
            return []

    # Map ScoreboardV3 format to expected dictionary format
    game_date_str = data.get("scoreboard", {}).get("gameDate")
    v3_games = data.get("scoreboard", {}).get("games", [])
    mapped_games = []
    for g in v3_games:
        mapped = {
            "GAME_ID": g.get("gameId"),
            "GAME_STATUS_TEXT": g.get("gameStatusText"),
            "HOME_TEAM_ID": g.get("homeTeam", {}).get("teamId"),
            "VISITOR_TEAM_ID": g.get("awayTeam", {}).get("teamId"),
            "home_score": g.get("homeTeam", {}).get("score"),
            "away_score": g.get("awayTeam", {}).get("score"),
            "GAME_DATE_EST": game_date_str,
        }
        mapped_games.append(mapped)
            
    return mapped_games


def upsert_game(session: Session, game_data: dict) -> None:
    """Upsert a single game row into the database.

    Expects game_data mapped from ScoreboardV3's format, requiring keys:
    GAME_ID, GAME_STATUS_TEXT, HOME_TEAM_ID, VISITOR_TEAM_ID,
    home_score, away_score, and GAME_DATE_EST.

    Args:
        session: Active DB session.
        game_data: A single mapped dict for the game.
    """
    game_id = game_data["GAME_ID"]
    
    # Infer season_type from the 3rd digit of game_id (001=Preseason, 002=Regular, 003=All-Star, 004=Playoffs, 005=Play-In, 006=IST)
    prefix_map = {
        '1': 'Pre Season',
        '2': 'Regular Season',
        '3': 'All-Star',
        '4': 'Playoffs',
        '5': 'Play-In',
        '6': 'Regular Season' # We count IST finals as Regular Season but flag them via is_tournament
    }
    season_type = prefix_map.get(game_id[2], 'Regular Season') if len(game_id) >= 3 else 'Regular Season'
    is_tournament = (game_id[2] == '6') if len(game_id) >= 3 else False

    # For bulk backfills, we might get string seasons. For nba_api, we need to map to YYYY-YY
    season_str = str(game_data.get("SEASON", ""))
    if not season_str and len(game_id) >= 5:
        # Infer from game_id, e.g. "0022500001" -> year 2025 -> "2025-26"
        try:
            year = 2000 + int(game_id[3:5])
            season_str = str(year)
        except ValueError:
            logger.warning(
                "game_invalid_id_format_skipped",
                game_id=game_id,
                game_date=game_data.get("GAME_DATE_EST"),
            )
            return
        
    if len(season_str) == 4 and season_str.isdigit():
        year = int(season_str)
        season_str = f"{year}-{str(year+1)[-2:]}"

    stmt = pg_insert(Game).values(
        game_id=game_id,
        game_date=game_data["GAME_DATE_EST"][:10],
        season=season_str,
        season_type=season_type,
        is_tournament=is_tournament,
        home_team_id=game_data["HOME_TEAM_ID"],
        away_team_id=game_data["VISITOR_TEAM_ID"],
        home_score=game_data.get("home_score"),
        away_score=game_data.get("away_score"),
        status="final",
    ).on_conflict_do_update(
        index_elements=["game_id"],
        set_={
            "status": "final",
            "home_score": game_data.get("home_score"),
            "away_score": game_data.get("away_score"),
        },
    )
    session.execute(stmt)


def upsert_box_score(session: Session, game_id: str, team_id: int, stats: dict) -> None:
    """Upsert a single team box score row."""
    stmt = pg_insert(TeamBoxScore).values(
        game_id=game_id,
        team_id=team_id,
        fgm=stats.get("FGM"),
        fga=stats.get("FGA"),
        fg3m=stats.get("FG3M"),
        fg3a=stats.get("FG3A"),
        ftm=stats.get("FTM"),
        fta=stats.get("FTA"),
        oreb=stats.get("OREB"),
        dreb=stats.get("DREB"),
        ast=stats.get("AST"),
        stl=stats.get("STL"),
        blk=stats.get("BLK"),
        tov=stats.get("TOV") or stats.get("TO"),
        pf=stats.get("PF"),
        pts=stats.get("PTS"),
    ).on_conflict_do_update(
        index_elements=["game_id", "team_id"],
        set_={
            "fgm": stats.get("FGM"),
            "fga": stats.get("FGA"),
            "fg3m": stats.get("FG3M"),
            "fg3a": stats.get("FG3A"),
            "ftm": stats.get("FTM"),
            "fta": stats.get("FTA"),
            "oreb": stats.get("OREB"),
            "dreb": stats.get("DREB"),
            "ast": stats.get("AST"),
            "stl": stats.get("STL"),
            "blk": stats.get("BLK"),
            "tov": stats.get("TOV") or stats.get("TO"),
            "pf": stats.get("PF"),
            "pts": stats.get("PTS"),
        },
    )
    session.execute(stmt)


def _map_v3_team_stats(team_data: dict) -> dict:
    """Map BoxScoreTraditionalV3 camelCase team stats to our uppercase key format.

    V3 nests team-level aggregated stats under ``team_data["statistics"]``.
    We map those to the uppercase keys that ``upsert_box_score`` expects.
    """
    stats = team_data["statistics"]
    return {
        "TEAM_ID": team_data["teamId"],
        "FGM": stats["fieldGoalsMade"],
        "FGA": stats["fieldGoalsAttempted"],
        "FG3M": stats["threePointersMade"],
        "FG3A": stats["threePointersAttempted"],
        "FTM": stats["freeThrowsMade"],
        "FTA": stats["freeThrowsAttempted"],
        "OREB": stats["reboundsOffensive"],
        "DREB": stats["reboundsDefensive"],
        "AST": stats["assists"],
        "STL": stats["steals"],
        "BLK": stats["blocks"],
        "TOV": stats["turnovers"],
        "PF": stats["foulsPersonal"],
        "PTS": stats["points"],
    }


def fetch_box_score_for_game(
    session: Session, game_id: str
) -> list[dict]:
    """Fetch team-level box score stats for a single game via BoxScoreTraditionalV3.

    Uses caching and retry with exponential backoff. Returns a list of
    2 dicts (home team, away team) with uppercase keys matching
    ``upsert_box_score``'s expected format.

    Args:
        session: Active DB session for cache access.
        game_id: The NBA game ID (e.g. ``"0022400061"``).

    Returns:
        List of 2 team stat dicts, or empty list on failure.
    """
    cache_key = f"boxscore:{game_id}"
    cached = _get_cache(session, cache_key)
    if cached is not None:
        logger.debug("cache_hit", key=cache_key)
        data = cached
    else:
        from nba_api.stats.endpoints import boxscoretraditionalv3

        _rate_limit()

        data = None
        for attempt in range(3):
            try:
                bs = boxscoretraditionalv3.BoxScoreTraditionalV3(game_id=game_id)
                data = bs.get_dict()

                _set_cache(session, cache_key, data)
                session.commit()

                logger.info("box_score_fetched", game_id=game_id)
                break
            except Exception as e:
                wait = 2**attempt * 5
                logger.warning(
                    "box_score_retry",
                    game_id=game_id,
                    attempt=attempt + 1,
                    error=str(e),
                    wait_seconds=wait,
                )
                time.sleep(wait)

        if data is None:
            logger.error("box_score_fetch_failed", game_id=game_id)
            return []

    bst = data.get("boxScoreTraditional")
    if not bst:
        logger.error("box_score_empty_response", game_id=game_id)
        return []

    result = []
    for side in ["homeTeam", "awayTeam"]:
        team_data = bst.get(side)
        if team_data and "statistics" in team_data:
            result.append(_map_v3_team_stats(team_data))

    return result
