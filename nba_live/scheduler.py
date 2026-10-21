"""Asyncio discovery loop and per-game pollers (Phase 0 — archive-only).

State machine per game (Phase 0 simplified):
  SCHEDULED → LIVE → FINAL_PENDING → FINALIZED (archive-only, no DB)

Discovery loop (runs every ``scoreboard_poll_seconds``):
  1. Fetch scoreboard.
  2. For each game, spawn/maintain a per-game poller task.
  3. Cover the ET-midnight boundary by also checking "yesterday"
     if any game is still not finalized.

Per-game poller:
  SCHEDULED: sleep until T-90 min, then poll box score every 60 s.
             At T-pregame_freeze_minutes, trigger the pregame prediction job.
             At T-pregame_freeze_close_minutes, trigger the 'close' prediction.
  LIVE:      poll box score + play-by-play every live_poll_seconds (±2 s jitter).
  FINAL_PENDING: poll every 60 s; after final_stable_polls consecutive
                 unchanged hashes, archive a forced final copy of both
                 endpoints and mark FINALIZED.
  FINALIZED: task exits.
"""

from __future__ import annotations

import asyncio
import datetime
import logging
import random
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from nba_live.alerts import check_stale_games, record_heartbeat, send_alert
from nba_live.archive import archive_payload
from nba_live.config import get_live_settings
from nba_live.http import get_client
from nba_live.jobs.pregame_predict import freeze_pregame_prediction
from nba_live.sources.nba_cdn import (
    fetch_boxscore,
    fetch_playbyplay,
    fetch_scoreboard,
)

logger = logging.getLogger(__name__)

ET = ZoneInfo("America/New_York")

# ------------------------------------------------------------------ #
# Game state machine                                                  #
# ------------------------------------------------------------------ #

class GameStatus(Enum):
    SCHEDULED = auto()
    LIVE = auto()
    FINAL_PENDING = auto()
    FINALIZED = auto()


@dataclass
class GameState:
    game_id: str
    status: GameStatus = GameStatus.SCHEDULED
    tip_utc: datetime.datetime | None = None
    game_date_et: str = ""            # YYYY-MM-DD
    home_tricode: str = ""
    away_tricode: str = ""
    # FINAL_PENDING stability tracking
    final_stable_count: int = 0
    last_bs_hash: str = ""
    last_pbp_hash: str = ""
    # Prediction freeze flags
    pregame_frozen: bool = False
    pregame_close_frozen: bool = False
    t5_alert_sent: bool = False

    @property
    def tip_utc_aware(self) -> datetime.datetime | None:
        if self.tip_utc is None:
            return None
        if self.tip_utc.tzinfo is None:
            return self.tip_utc.replace(tzinfo=datetime.timezone.utc)
        return self.tip_utc


# ------------------------------------------------------------------ #
# Scoreboard parsing helpers (minimal, field-name-safe)              #
# ------------------------------------------------------------------ #

def _parse_scoreboard_games(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract the games list from a scoreboard payload.

    Handles the expected structure: ``payload["scoreboard"]["games"]``.
    Returns an empty list on any structural mismatch (fail-safe).
    """
    try:
        return payload["scoreboard"]["games"]
    except (KeyError, TypeError):
        logger.warning("scoreboard_unexpected_shape keys=%s", list(payload.keys()))
        return []


def _parse_tip_utc(raw_game: dict[str, Any]) -> datetime.datetime | None:
    """Parse ``gameTimeUTC`` from a scoreboard game entry."""
    raw = raw_game.get("gameTimeUTC") or raw_game.get("gameDateTimeUTC")
    if not raw:
        return None
    try:
        # NBA format: "2026-10-22T00:00:00Z" — always UTC
        return datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        logger.warning("tip_utc_parse_failed raw=%r", raw)
        return None


def _et_date_from_utc(utc_dt: datetime.datetime | None, fallback: str) -> str:
    """Convert a UTC datetime to a YYYY-MM-DD ET date string."""
    if utc_dt is None:
        return fallback
    return utc_dt.astimezone(ET).strftime("%Y-%m-%d")


# ------------------------------------------------------------------ #
# Per-game poller                                                     #
# ------------------------------------------------------------------ #

async def _poll_game(
    state: GameState,
    client: httpx.AsyncClient,
) -> None:
    """Asyncio task: poll one game from SCHEDULED through FINALIZED."""
    settings = get_live_settings()
    game_id = state.game_id

    logger.info(
        "poller_start game_id=%s tip=%s",
        game_id, state.tip_utc_aware,
    )

    while state.status != GameStatus.FINALIZED:
        now_utc = datetime.datetime.now(datetime.timezone.utc)

        # ---------------------------------------------------------- #
        # SCHEDULED: sleep until T-90min, then poll detail           #
        # ---------------------------------------------------------- #
        if state.status == GameStatus.SCHEDULED:
            tip = state.tip_utc_aware
            if tip is not None:
                seconds_to_pretip = (tip - now_utc).total_seconds() - (settings.pretip_poll_start_minutes * 60)
                if seconds_to_pretip > 0:
                    sleep_s = min(seconds_to_pretip, settings.scoreboard_poll_seconds)
                    logger.debug(
                        "poller_sleep_until_pretip game_id=%s sleep_s=%.0f",
                        game_id, sleep_s,
                    )
                    await asyncio.sleep(sleep_s)
                    continue

                # ---- Pregame prediction freeze ---- #
                minutes_to_tip = (tip - now_utc).total_seconds() / 60.0
                if minutes_to_tip > 0:
                    # T-20 or late pregame freeze
                    if not state.pregame_frozen and minutes_to_tip <= settings.pregame_freeze_minutes:
                        # If more than 18 mins to tip, it's normal t20; otherwise late
                        kind = "pregame_t20" if minutes_to_tip >= 18.0 else "pregame_late"
                        await _try_freeze_prediction(state, kind, client)
                        state.pregame_frozen = True

                    # T-5 close freeze
                    if not state.pregame_close_frozen and minutes_to_tip <= settings.pregame_freeze_close_minutes:
                        await _try_freeze_prediction(state, "pregame_t5", client)
                        state.pregame_close_frozen = True

                    # Alert if scheduled game has NO pregame prediction at T-5
                    if minutes_to_tip <= 5.0 and not state.t5_alert_sent:
                        from nba_live.jobs.pregame_predict import find_existing_prediction
                        p_t20 = find_existing_prediction(settings.predictions_dir, game_id, "pregame_t20")
                        p_late = find_existing_prediction(settings.predictions_dir, game_id, "pregame_late")
                        p_t5 = find_existing_prediction(settings.predictions_dir, game_id, "pregame_t5")
                        if not (p_t20 or p_late or p_t5):
                            logger.warning("no_pregame_prediction_at_t5 game_id=%s", game_id)
                            await send_alert(
                                f"⚠️ *NBA Live Alert* — scheduled game `{game_id}` "
                                f"({state.away_tricode} @ {state.home_tricode}) has NO pregame prediction at T-5 "
                                f"(scheduled tip: {tip.isoformat()}).",
                                client=client,
                            )
                        state.t5_alert_sent = True

            # Poll box score for inactives/lineup data
            bs = await fetch_boxscore(client, game_id)
            if bs is not None:
                changed, _ = archive_payload(
                    bs,
                    game_id=game_id,
                    endpoint="boxscore",
                    game_date=state.game_date_et,
                )
                # If box score now has a live/final status in it, promote
                try:
                    inner_status = bs["game"]["gameStatus"]
                    if inner_status == 2:
                        logger.info("game_now_live game_id=%s", game_id)
                        state.status = GameStatus.LIVE
                        continue
                    elif inner_status == 3:
                        logger.info("game_status3_from_boxscore game_id=%s", game_id)
                        state.status = GameStatus.FINAL_PENDING
                        continue
                except (KeyError, TypeError):
                    pass

            record_heartbeat(f"game_poller_{game_id}")
            await asyncio.sleep(60)

        # ---------------------------------------------------------- #
        # LIVE: poll box score + play-by-play at live_poll_seconds    #
        # ---------------------------------------------------------- #
        elif state.status == GameStatus.LIVE:
            jitter = random.uniform(-2, 2)
            interval = settings.live_poll_seconds + jitter

            bs, pbp = await asyncio.gather(
                fetch_boxscore(client, game_id),
                fetch_playbyplay(client, game_id),
            )

            if bs is not None:
                archive_payload(
                    bs, game_id=game_id, endpoint="boxscore",
                    game_date=state.game_date_et,
                )
                try:
                    inner_status = bs["game"]["gameStatus"]
                    if inner_status == 3:
                        logger.info("game_final game_id=%s", game_id)
                        state.status = GameStatus.FINAL_PENDING
                        state.final_stable_count = 0
                except (KeyError, TypeError):
                    pass

            if pbp is not None:
                archive_payload(
                    pbp, game_id=game_id, endpoint="playbyplay",
                    game_date=state.game_date_et,
                )

            record_heartbeat(f"game_poller_{game_id}")
            await asyncio.sleep(max(interval, 5))

        # ---------------------------------------------------------- #
        # FINAL_PENDING: stability check before marking finalized     #
        # ---------------------------------------------------------- #
        elif state.status == GameStatus.FINAL_PENDING:
            bs, pbp = await asyncio.gather(
                fetch_boxscore(client, game_id),
                fetch_playbyplay(client, game_id),
            )

            bs_unchanged = False
            if bs is not None:
                written, sha = archive_payload(
                    bs, game_id=game_id, endpoint="boxscore",
                    game_date=state.game_date_et,
                )
                if not written:  # hash unchanged
                    bs_unchanged = True
                state.last_bs_hash = sha

            if pbp is not None:
                archive_payload(
                    pbp, game_id=game_id, endpoint="playbyplay",
                    game_date=state.game_date_et,
                )

            if bs_unchanged:
                state.final_stable_count += 1
                logger.info(
                    "final_stability game_id=%s count=%d/%d",
                    game_id, state.final_stable_count, settings.final_stable_polls,
                )
            else:
                state.final_stable_count = 0

            if state.final_stable_count >= settings.final_stable_polls:
                # Force-write guaranteed final copies
                if bs is not None:
                    archive_payload(
                        bs, game_id=game_id, endpoint="boxscore",
                        game_date=state.game_date_et, force=True,
                    )
                if pbp is not None:
                    archive_payload(
                        pbp, game_id=game_id, endpoint="playbyplay",
                        game_date=state.game_date_et, force=True,
                    )
                logger.info("game_finalized game_id=%s", game_id)
                state.status = GameStatus.FINALIZED
                # Update feature state incrementally upon game finalization
                try:
                    from nba_live.jobs.update_state import update_feature_state
                    update_feature_state()
                except Exception as exc:
                    logger.warning("finalize_update_state_failed game_id=%s exc=%s", game_id, exc)
                break

            record_heartbeat(f"game_poller_{game_id}")
            await asyncio.sleep(60)

    logger.info("poller_done game_id=%s", game_id)


async def _try_freeze_prediction(
    state: GameState,
    kind: str,
    client: httpx.AsyncClient,
) -> None:
    """Run the pregame prediction freeze, catching all errors."""
    try:
        await freeze_pregame_prediction(
            game_id=state.game_id,
            game_date_et=state.game_date_et,
            home_tricode=state.home_tricode,
            away_tricode=state.away_tricode,
            kind=kind,
            tip_utc=state.tip_utc_aware,
        )
    except Exception as exc:
        logger.error(
            "pregame_freeze_failed game_id=%s kind=%s exc=%s",
            state.game_id, kind, exc,
        )
        await send_alert(
            f"⚠️ *NBA Live* — pregame freeze failed for `{state.game_id}` "
            f"(kind={kind}): {exc}",
            client=client,
        )


# ------------------------------------------------------------------ #
# Discovery loop                                                      #
# ------------------------------------------------------------------ #

async def run_discovery_loop() -> None:
    """Main entry point: discover games and manage per-game poller tasks.

    Runs indefinitely until cancelled.
    """
    settings = get_live_settings()
    # game_id → GameState
    game_states: dict[str, GameState] = {}
    # game_id → asyncio.Task
    poller_tasks: dict[str, asyncio.Task] = {}

    async with get_client() as client:
        # Incremental state update at worker startup
        try:
            from nba_live.jobs.update_state import update_feature_state
            update_feature_state()
        except Exception as exc:
            logger.warning("startup_update_state_failed exc=%s", exc)

        await send_alert("🚀 *NBA Live Worker* — started (Phase 0 hardened)", client=client)
        try:
            while True:
                try:
                    await _discovery_tick(game_states, poller_tasks, client)
                    record_heartbeat("discovery_loop")

                    # Heartbeat alert check
                    live_ids = [
                        gid for gid, gs in game_states.items()
                        if gs.status == GameStatus.LIVE
                    ]
                    if live_ids:
                        await check_stale_games(live_ids, client)

                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.error("discovery_loop_error exc=%s", exc, exc_info=True)
                    await send_alert(
                        f"⚠️ *NBA Live* — discovery loop error: `{exc}`",
                        client=client,
                    )

                await asyncio.sleep(settings.scoreboard_poll_seconds)
        except asyncio.CancelledError:
            logger.info("discovery_loop_cancelled — shutting down")
            for task in poller_tasks.values():
                task.cancel()
            await send_alert("🛑 *NBA Live Worker* — stopped gracefully", client=client)
            raise
        except Exception as exc:
            logger.error("worker_fatal_error exc=%s", exc, exc_info=True)
            await send_alert(f"🚨 *NBA Live Worker* — fatal crash: `{exc}`", client=client)
            raise


async def _discovery_tick(
    game_states: dict[str, GameState],
    poller_tasks: dict[str, asyncio.Task],
    client: httpx.AsyncClient,
) -> None:
    """One iteration of the discovery loop."""
    payload = await fetch_scoreboard(client)
    if payload is None:
        logger.warning("scoreboard_fetch_failed")
        return

    # Archive the scoreboard (game_id="scoreboard" is a sentinel)
    today_et = datetime.datetime.now(ET).strftime("%Y-%m-%d")
    archive_payload(
        payload,
        game_id="__scoreboard__",
        endpoint="scoreboard",
        game_date=today_et,
    )

    games_raw = _parse_scoreboard_games(payload)
    logger.info("scoreboard_games discovered=%d", len(games_raw))

    for raw_game in games_raw:
        game_id = raw_game.get("gameId")
        if not game_id:
            continue

        # Build or update state
        if game_id not in game_states:
            tip = _parse_tip_utc(raw_game)
            date_et = _et_date_from_utc(tip, today_et)
            state = GameState(
                game_id=game_id,
                tip_utc=tip,
                game_date_et=date_et,
                home_tricode=raw_game.get("homeTeam", {}).get("teamTricode", ""),
                away_tricode=raw_game.get("awayTeam", {}).get("teamTricode", ""),
            )
            game_states[game_id] = state
            logger.info(
                "game_discovered game_id=%s tip=%s home=%s away=%s",
                game_id, tip, state.home_tricode, state.away_tricode,
            )
        else:
            state = game_states[game_id]
            # Keep tip_utc fresh from the scoreboard (it can be updated)
            tip = _parse_tip_utc(raw_game)
            if tip and not state.tip_utc:
                state.tip_utc = tip

        # Promote status from the scoreboard's gameStatus field
        cdn_status = raw_game.get("gameStatus")
        if cdn_status == 2 and state.status == GameStatus.SCHEDULED:
            state.status = GameStatus.LIVE
            logger.info("game_promoted_live game_id=%s", game_id)
        elif cdn_status == 3 and state.status in (GameStatus.SCHEDULED, GameStatus.LIVE):
            state.status = GameStatus.FINAL_PENDING
            logger.info("game_promoted_final_pending game_id=%s", game_id)

        # Spawn poller task if not already running and not finalized
        if game_id not in poller_tasks or poller_tasks[game_id].done():
            if state.status != GameStatus.FINALIZED:
                task = asyncio.create_task(
                    _poll_game(state, client),
                    name=f"poller_{game_id}",
                )
                poller_tasks[game_id] = task
                logger.info("poller_spawned game_id=%s", game_id)
