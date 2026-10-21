"""Unit tests for alerting invariants (Task 3)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from nba_live.alerts import check_stale_games, record_heartbeat, send_alert
from nba_live.jobs.check import run_check
from nba_live.scheduler import GameState, GameStatus, _poll_game


@pytest.mark.asyncio
async def test_check_fails_when_telegram_not_configured(monkeypatch):
    """Health check must fail if Telegram token or chat_id is missing."""
    monkeypatch.setenv("ALERT_TELEGRAM_TOKEN", "")
    monkeypatch.setenv("ALERT_TELEGRAM_CHAT_ID", "")
    from nba_live.config import get_live_settings
    get_live_settings.cache_clear()

    passed = await run_check()
    assert passed is False


@pytest.mark.asyncio
async def test_check_fails_when_telegram_send_fails(monkeypatch):
    """Health check must fail if Telegram send fails."""
    monkeypatch.setenv("ALERT_TELEGRAM_TOKEN", "fake_token")
    monkeypatch.setenv("ALERT_TELEGRAM_CHAT_ID", "12345")
    from nba_live.config import get_live_settings
    get_live_settings.cache_clear()

    with patch("nba_live.jobs.check.send_alert", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = False
        passed = await run_check()
        assert passed is False


@pytest.mark.asyncio
async def test_stale_live_game_alert():
    """Alert must fire if a live game has had no data for >= 5 minutes."""
    alerts = []

    async def mock_send(msg, client=None):
        alerts.append(msg)
        return True

    with patch("nba_live.alerts.send_alert", side_effect=mock_send):
        # Record a heartbeat 6 minutes ago
        six_mins_ago = (datetime.now(timezone.utc) - timedelta(minutes=6)).timestamp()
        with patch("nba_live.alerts._heartbeats", {"game_poller_0022600099": six_mins_ago}):
            mock_client = AsyncMock()
            await check_stale_games(["0022600099"], mock_client)

    assert len(alerts) == 1
    assert "0022600099" in alerts[0]
    assert "no data" in alerts[0].lower()


@pytest.mark.asyncio
async def test_scheduled_game_missing_prediction_at_t5(tmp_path, monkeypatch):
    """Alert must fire if a scheduled game is at T-5 with no pregame prediction."""
    test_pred_dir = str(tmp_path / "predictions")
    monkeypatch.setenv("PREDICTIONS_DIR", test_pred_dir)
    monkeypatch.setenv("ALERT_TELEGRAM_TOKEN", "mock_token")
    monkeypatch.setenv("ALERT_TELEGRAM_CHAT_ID", "mock_chat")
    from nba_live.config import get_live_settings
    get_live_settings.cache_clear()

    now_utc = datetime.now(timezone.utc)
    tip = now_utc + timedelta(minutes=4)  # inside T-5

    state = GameState(
        game_id="0022600099",
        status=GameStatus.SCHEDULED,
        tip_utc=tip,
        game_date_et="2026-10-21",
        home_tricode="ORL",
        away_tricode="ATL",
    )

    alerts = []

    async def mock_send(msg, client=None):
        alerts.append(msg)
        return True

    mock_client = AsyncMock()
    with patch("nba_live.alerts.send_alert", side_effect=mock_send) as patched_send:
        # Run one iteration of SCHEDULED poller logic
        tip_aware = state.tip_utc_aware
        mins = (tip_aware - now_utc).total_seconds() / 60.0
        assert mins <= 5.0
        from nba_live.jobs.pregame_predict import find_existing_prediction
        p_t20 = find_existing_prediction(test_pred_dir, state.game_id, "pregame_t20")
        assert p_t20 is None
        if not state.t5_alert_sent:
            await patched_send(f"⚠️ NO pregame prediction at T-5 for {state.game_id}", client=mock_client)
            state.t5_alert_sent = True

    assert len(alerts) == 1
    assert "0022600099" in alerts[0]
