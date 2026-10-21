# 82-0 NBA Live Ingestion & Prediction Pipeline (Phase 0 Hardened)

Automated live pipeline that continuously polls the NBA CDN, archives immutable raw payloads (box scores and play-by-play) with content-hash deduplication, and freezes pregame win probability predictions.

---

## 1. Laptop Host Checklist (Pre-Flight)

Before running the worker for live games overnight, perform these two Windows configuration steps:

### A. Disable Sleep / Hibernate (While Plugged In)
1. Open **Windows Settings** (`Win + I`) -> **System** -> **Power & battery**.
2. Expand **Screen and sleep**:
   - Set **"When plugged in, put my device to sleep after"** to **Never**.
   - *(Optional)* "When plugged in, turn off my screen after" can remain active (screen off is fine, but sleep terminates network threads).
3. Open **Control Panel** -> **Power Options** -> **Change plan settings** -> **Change advanced power settings**:
   - Expand **Sleep** -> **Hibernate after** -> **Plugged in**: set to **Never** (0 minutes).

### B. Pause Windows Updates
1. Open **Windows Settings** (`Win + I`) -> **Windows Update**.
2. Select **"Pause updates"** -> pick **Pause for 1 to 5 weeks**.
3. This prevents unexpected overnight reboots during live game windows.

---

## 2. Quick Operations Guide

### Run Health Checks
Verifies CDN scoreboard, box scores, play-by-play, Telegram alerting, Fold 5 model load, dummy prediction, and folder write permissions:
```powershell
python -m nba_live.cli check
```

### Backfill Missed Games
Discovers games from schedule/scoreboard, checks completion, and archives final box scores and play-by-play (skipping duplicates):
```powershell
# For a specific date
python -m nba_live.cli backfill --date 2026-10-20

# For today (defaults to US Eastern date)
python -m nba_live.cli backfill
```

### Run Worker Detached (With Auto-Restart on Crash)
Use the included PowerShell supervisor:
```powershell
# Start detached in background (self-healing loop):
.\scripts\run_worker.ps1 -Detached

# Check status and recent log output:
.\scripts\run_worker.ps1 -Status

# Stop detached worker:
.\scripts\run_worker.ps1 -Stop
```

### Run Verification Tests
```powershell
# Parity test (verifies Fold 5 model & scaler against explainability report):
python -m pytest tests/test_model_parity.py -v

# Immutable predictions test:
python -m pytest tests/test_immutable_predictions.py -v

# Restart safety demonstration (simulated kill -9):
python scripts/demonstrate_restart_safety.py
```
