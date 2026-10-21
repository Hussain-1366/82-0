"""Telegram alert helper and heartbeat tracker for Phase 0.

Telegram bot alerts (§15 Q5):
- Send a message via the Bot API: POST /sendMessage.
- If token/chat ID are blank, alerts are silently suppressed (log only).

Heartbeat:
- Phase 0: in-memory only (written to a JSON file in archive_dir).
- Phase 1+: will also write to the DB ``heartbeat`` table.

Usage::

    from nba_live.alerts import send_alert, record_heartbeat

    await send_alert("⚠️ No data for 5 minutes on game 0022500976")
    record_heartbeat("discovery_loop")
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone

import httpx

from nba_live.config import get_live_settings

logger = logging.getLogger(__name__)

# In-memory heartbeat registry: component_name → last_ok_epoch
_heartbeats: dict[str, float] = {}


async def send_alert(message: str, *, client: httpx.AsyncClient | None = None) -> bool:
    """Send a Telegram alert message.

    Args:
        message: Text of the alert (Markdown OK).
        client: Optional existing httpx client.  If None, a temporary
                client is created for this call.

    Returns:
        True if the message was sent successfully, False otherwise.
    """
    settings = get_live_settings()
    token = settings.alert_telegram_token
    chat_id = settings.alert_telegram_chat_id

    if not token or not chat_id:
        logger.warning("alert_suppressed (no Telegram config): %s", message)
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": message, "parse_mode": "Markdown"}

    async def _send(c: httpx.AsyncClient) -> bool:
        try:
            resp = await c.post(url, json=payload, timeout=10.0)
            if resp.status_code == 200:
                logger.info("telegram_alert_sent chat_id=%s", chat_id)
                return True
            logger.warning(
                "telegram_alert_failed status=%d body=%s",
                resp.status_code, resp.text[:200],
            )
            return False
        except Exception as exc:
            logger.error("telegram_alert_error exc=%s", exc)
            return False

    if client is not None:
        return await _send(client)

    async with httpx.AsyncClient() as temp:
        return await _send(temp)


def record_heartbeat(component: str) -> None:
    """Record a successful heartbeat for a component.

    Writes to the in-memory registry and also flushes to a JSON file
    so that external monitoring can inspect it.

    Args:
        component: A short string identifying the component
                   (e.g. ``"discovery_loop"``, ``"game_poller_0022500976"``).
    """
    now = time.time()
    _heartbeats[component] = now

    settings = get_live_settings()
    hb_path = os.path.join(settings.archive_dir, "heartbeat.json")
    os.makedirs(os.path.dirname(hb_path) if os.path.dirname(hb_path) else ".", exist_ok=True)

    try:
        snapshot = {
            k: datetime.fromtimestamp(v, tz=timezone.utc).isoformat()
            for k, v in _heartbeats.items()
        }
        with open(hb_path, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, indent=2)
    except OSError as exc:
        logger.warning("heartbeat_write_failed exc=%s", exc)


def last_heartbeat_age(component: str) -> float | None:
    """Return seconds since the last heartbeat, or None if never recorded."""
    ts = _heartbeats.get(component)
    if ts is None:
        return None
    return time.time() - ts


async def check_stale_games(
    live_game_ids: list[str],
    client: httpx.AsyncClient,
) -> None:
    """Alert if any live game has gone silent for too long.

    Called periodically by the scheduler.

    Args:
        live_game_ids: Game IDs currently in LIVE state.
        client: Active httpx client for sending alerts.
    """
    settings = get_live_settings()
    threshold = settings.alert_no_data_minutes * 60

    for game_id in live_game_ids:
        component = f"game_poller_{game_id}"
        age = last_heartbeat_age(component)
        if age is None or age > threshold:
            msg = (
                f"⚠️ *NBA Live* — no data for game `{game_id}` "
                f"for {int(age or 0)//60}m{int(age or 0)%60:02d}s. "
                "Check the worker."
            )
            await send_alert(msg, client=client)
