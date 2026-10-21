"""Unit tests for final-stability rule and poller triggers (Task 4)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from nba_live.scheduler import GameState, GameStatus, _poll_game


@pytest.mark.asyncio
async def test_final_stability_rule(tmp_path, monkeypatch):
    """Verify that FINAL_PENDING requires 3 consecutive unchanged hashes before finalizing."""
    test_archive_dir = str(tmp_path / "archive")
    monkeypatch.setenv("ARCHIVE_DIR", test_archive_dir)
    from nba_live.config import get_live_settings
    get_live_settings.cache_clear()

    state = GameState(
        game_id="0022600099",
        status=GameStatus.FINAL_PENDING,
        game_date_et="2026-10-21",
        home_tricode="ORL",
        away_tricode="ATL",
    )

    sample_bs_1 = {"game": {"gameId": "0022600099", "gameStatus": 3, "score": 100}}
    sample_bs_2 = {"game": {"gameId": "0022600099", "gameStatus": 3, "score": 102}}  # stat correction
    sample_pbp = {"game": {"actions": []}}

    # We mock fetch_boxscore to return:
    # Poll 0: initial write (written=True, unchanged=False, count=0)
    # Poll 1: unchanged (written=False, unchanged=True, count=1)
    # Poll 2: changed/stat correction (written=True, unchanged=False, count resets to 0)
    # Poll 3: unchanged (count=1)
    # Poll 4: unchanged (count=2)
    # Poll 5: unchanged (count=3 -> triggers finalization)
    bs_returns = [
        sample_bs_1,  # initial
        sample_bs_1,  # unchanged (count 1)
        sample_bs_2,  # stat correction (count resets to 0)
        sample_bs_2,  # unchanged (count 1)
        sample_bs_2,  # unchanged (count 2)
        sample_bs_2,  # unchanged (count 3 -> finalize)
    ]

    mock_client = AsyncMock()
    update_state_called = False

    def mock_update_state():
        nonlocal update_state_called
        update_state_called = True
        return {}

    poll_idx = 0

    async def mock_fetch_bs(c, gid):
        nonlocal poll_idx
        res = bs_returns[min(poll_idx, len(bs_returns) - 1)]
        poll_idx += 1
        return res

    async def mock_fetch_pbp(c, gid):
        return sample_pbp

    async def instant_sleep(secs):
        # Do not wait 60s in tests
        pass

    with patch("nba_live.scheduler.fetch_boxscore", side_effect=mock_fetch_bs), \
         patch("nba_live.scheduler.fetch_playbyplay", side_effect=mock_fetch_pbp), \
         patch("nba_live.scheduler.asyncio.sleep", side_effect=instant_sleep), \
         patch("nba_live.jobs.update_state.update_feature_state", side_effect=mock_update_state):

        await _poll_game(state, mock_client)

    assert state.status == GameStatus.FINALIZED
    assert state.final_stable_count >= 3
    assert update_state_called is True
