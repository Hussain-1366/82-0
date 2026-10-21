"""Health check command for nba_live pipeline.

Verifies:
1. Scoreboard fetch from NBA CDN
2. Completed game box score and play-by-play fetch
3. Telegram alert test
4. Model artifacts load + dummy prediction
5. Archive and predictions directories writable
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from typing import Any

import numpy as np

from nba_live.alerts import send_alert
from nba_live.config import get_live_settings
from nba_live.http import get_client
from nba_live.jobs.pregame_predict import FEATURE_COLUMNS, load_model_and_scaler
from nba_live.sources.nba_cdn import (
    fetch_boxscore_with_status,
    fetch_playbyplay_with_status,
    fetch_scoreboard,
)

logger = logging.getLogger(__name__)


async def run_check() -> bool:
    """Run all system checks and print PASS/FAIL for each."""
    settings = get_live_settings()
    results: list[tuple[str, bool, str]] = []

    print("\n==========================================")
    print("NBA Live Pipeline -- System Health Check")
    print("==========================================")

    async with get_client() as client:
        # 1. Scoreboard fetch
        try:
            sb = await fetch_scoreboard(client)
            if sb and "scoreboard" in sb and isinstance(sb["scoreboard"].get("games"), list):
                n_games = len(sb["scoreboard"]["games"])
                results.append(("Scoreboard fetch", True, f"200 OK ({n_games} games on board)"))
            else:
                results.append(("Scoreboard fetch", False, "Invalid scoreboard payload"))
        except Exception as exc:
            results.append(("Scoreboard fetch", False, str(exc)))

        # 2. Box score and play-by-play fetch for a completed game
        sample_completed_game = "0022600001"
        try:
            bs_status, bs_data = await fetch_boxscore_with_status(client, sample_completed_game)
            if bs_status == 200 and bs_data:
                results.append(("Box score fetch (completed game)", True, f"200 OK (game {sample_completed_game})"))
            else:
                results.append(("Box score fetch (completed game)", False, f"HTTP {bs_status}"))
        except Exception as exc:
            results.append(("Box score fetch (completed game)", False, str(exc)))

        try:
            pbp_status, pbp_data = await fetch_playbyplay_with_status(client, sample_completed_game)
            if pbp_status == 200 and pbp_data:
                results.append(("Play-by-play fetch (completed game)", True, f"200 OK (game {sample_completed_game})"))
            else:
                results.append(("Play-by-play fetch (completed game)", False, f"HTTP {pbp_status}"))
        except Exception as exc:
            results.append(("Play-by-play fetch (completed game)", False, str(exc)))

        # 3. Test Telegram alert
        try:
            if not settings.alert_telegram_token or not settings.alert_telegram_chat_id:
                results.append((
                    "Telegram alert",
                    False,
                    "FAIL: Telegram not configured (ALERT_TELEGRAM_TOKEN / ALERT_TELEGRAM_CHAT_ID missing in .env)",
                ))
            else:
                sent = await send_alert("🔔 *NBA Live* — test check alert", client=client)
                if sent:
                    results.append(("Telegram alert", True, "Message delivered successfully"))
                else:
                    results.append(("Telegram alert", False, "Failed to send message via Telegram Bot API"))
        except Exception as exc:
            results.append(("Telegram alert", False, str(exc)))

    # 4. Model artifacts load plus dummy prediction
    try:
        import pandas as pd
        model, scaler, model_ver = load_model_and_scaler()
        # Dummy prediction
        dummy_raw = pd.DataFrame(
            [[100.0, 0.01, -0.01, 0.02, 0.01, 1600.0, 1500.0, 2.0, 1.0]],
            columns=FEATURE_COLUMNS,
        )
        scaled = scaler.transform(dummy_raw)
        df_scaled = pd.DataFrame(scaled, columns=FEATURE_COLUMNS)
        prob = float(model.predict_proba(df_scaled)[0, 1])
        results.append((
            "Model artifacts load + prediction",
            True,
            f"Loaded v={model_ver}, dummy P(home)={prob:.4f}",
        ))
    except Exception as exc:
        results.append(("Model artifacts load + prediction", False, str(exc)))

    # 5. Archive and predictions folders writable
    try:
        os.makedirs(settings.archive_dir, exist_ok=True)
        archive_test = os.path.join(settings.archive_dir, ".write_test")
        with open(archive_test, "w") as f:
            f.write("ok")
        os.remove(archive_test)

        os.makedirs(settings.predictions_dir, exist_ok=True)
        pred_test = os.path.join(settings.predictions_dir, ".write_test")
        with open(pred_test, "w") as f:
            f.write("ok")
        os.remove(pred_test)

        results.append((
            "Archive and predictions folders writable",
            True,
            f"archive={settings.archive_dir}, predictions={settings.predictions_dir}",
        ))
    except Exception as exc:
        results.append(("Archive and predictions folders writable", False, str(exc)))

    # Output results
    all_passed = True
    for name, passed, detail in results:
        status_tag = "[PASS]" if passed else "[FAIL]"
        print(f"{status_tag} {name:<40} : {detail}")
        if not passed:
            all_passed = False

    print("------------------------------------------")
    if all_passed:
        print("OVERALL CHECK: ALL CHECKS PASSED [PASS]\n")
    else:
        print("OVERALL CHECK: ONE OR MORE CHECKS FAILED [FAIL]\n")

    return all_passed
