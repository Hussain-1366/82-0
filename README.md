# 82-0

A personal NBA intelligence system I built to see whether I could beat publicly available game predictions using only the information available before tip-off. No injury data, no odds feeds, no real-time lineup scraping — just ratings, shooting efficiency, and rest.

The name is obviously a joke. NBA teams don't go 82-0. But it felt right for a project about taking team performance seriously.

---

## What this actually does

At its core, 82-0 is a game win probability model that runs live during the NBA season. Before each game tips off, it freezes a prediction: a probability that the home team wins, computed from two things — how good each team has been all season (Glicko-2 ratings) and how efficient they've been recently (EWMA of Dean Oliver's Four Factors).

The live pipeline runs as a background process on my laptop. Every 15 seconds during live games, it pulls box scores and play-by-play from the NBA's unofficial CDN, archives them to disk, and tracks game state. When a game goes final, it automatically updates the team ratings and feature state so tonight's predictions are informed by last night's results.

The model itself is a Logistic Regression trained on 16+ seasons of NBA data. I tried XGBoost extensively. It produced virtually identical log loss (0.614 vs 0.618). Linear models win when your feature space is already this well-structured.

---

## Architecture overview

```
 NBA CDN (cdn.nba.com)
       │
       ├── scoreboard  ── discovery loop (every 60s)
       ├── boxscore    ── per-game poller (every 15s live)
       └── playbyplay  ── per-game poller (every 15s live)
                │
                ▼
        [Raw Archive]                  ← gzip JSON, content-hash deduped
        archive/{date}/{game_id}/      ← never overwrites, replay-safe
                │
                ├── Pregame predictions frozen at T-20 and T-5
                │   predictions/{date}/{game_id}_{kind}_{version}.json
                │
                └── On finalization → update_state
                    data/feature_state.json (Glicko + EWMA, incremental)
```

**Everything runs in a single asyncio process.** One discovery loop, one poller task per active game. No microservices, no Celery, no Kafka. It's a laptop project.

---

## The model

### Features (9 total)

| Feature | What it captures |
|---|---|
| `delta_glicko_rating` | Rating gap between home and away (home − away) |
| `home_glicko_rating` | Absolute home team quality |
| `away_glicko_rating` | Absolute away team quality |
| `delta_ewma_efg` | eFG% differential (EWMA, halflife=15 games) |
| `delta_ewma_tov` | Turnover% differential |
| `delta_ewma_oreb` | Offensive rebound% differential |
| `delta_ewma_ftr` | Free throw rate differential |
| `home_rest_days` | Days since home team last played |
| `away_rest_days` | Days since away team last played |

### What the intercept tells you

The model intercept is `+0.2521`. When every feature is exactly league average, the sigmoid gives a **56.26% home win probability**. That's not a model artifact — that's home court advantage, baked into 16 seasons of NBA data.

### Feature importance (by scaled coefficient magnitude)

1. `delta_glicko_rating` — biggest single mover
2. `home_glicko_rating` — absolute quality matters a lot
3. `delta_ewma_efg` — eFG% is the most important Four Factor by far
4. `away_glicko_rating`
5. `delta_ewma_tov`
6. `delta_ewma_oreb`
7. `away_rest_days`
8. `delta_ewma_ftr`
9. `home_rest_days`

### Validation methodology

Walk-forward cross-validation with strict separation between hyperparameter selection and fold evaluation. Hyperparameters are selected once on a held-out inner split before the fold loop begins — it's structurally impossible to leak future test data into HP selection.

**Fold 5 test metrics:** Log Loss ≈ 0.614–0.618, Brier Score ≈ 0.223

Full worked example with exact arithmetic for MIN @ OKC (March 15, 2026): see [`outputs/model_explainability.md`](outputs/model_explainability.md).

---

## Project layout

```
82-0/
├── src/                          # Core library (ratings, features, modeling, API)
│   ├── ratings/
│   │   └── glicko2.py            # Hand-rolled Glicko-2 implementation
│   ├── features/
│   │   ├── four_factors.py       # Dean Oliver's Four Factors (pure Pandas)
│   │   └── builder.py            # Feature engineering pipeline
│   ├── modeling/
│   │   ├── validation.py         # Walk-forward CV with HP isolation
│   │   ├── dataset.py            # Feature/target assembly
│   │   └── report.py             # Metrics and explainability
│   ├── ingestion/
│   │   └── game_fetcher.py       # Historical data ingestion (nba_api)
│   ├── api/                      # FastAPI REST API
│   │   └── routers/              # /teams, /games, /features, /health
│   └── models/                   # SQLAlchemy ORM models
│
├── nba_live/                     # Live ingestion pipeline
│   ├── scheduler.py              # Asyncio discovery loop + per-game pollers
│   ├── archive.py                # Immutable raw payload storage
│   ├── alerts.py                 # Telegram alerts + heartbeat tracker
│   ├── config.py                 # Pydantic-settings (all env vars)
│   ├── http.py                   # httpx client with token bucket rate limiter
│   ├── cli.py                    # CLI entry point
│   └── jobs/
│       ├── pregame_predict.py    # Freeze win probability before tip-off
│       ├── update_state.py       # Incremental Glicko + EWMA state update
│       ├── backfill.py           # Backfill historical game archives
│       ├── check.py              # System health check
│       └── status.py            # Live schedule + prediction status display
│
├── scripts/                      # One-off analysis and backfill scripts
├── models/                       # Trained model artifacts (joblib)
│   ├── fold5_model.joblib        # Fold 5 LogisticRegression
│   └── fold5_scaler.joblib       # Fitted StandardScaler
├── data/
│   └── feature_state.json        # Incremental team state (Glicko + EWMA)
├── tests/                        # pytest test suite (55 tests)
├── docs/                         # Design docs and implementation plans
├── outputs/
│   └── model_explainability.md   # Full coefficient walkthrough with real game example
├── alembic/                      # Database migrations
├── docker-compose.yml            # Postgres + app + worker
├── Dockerfile
└── pyproject.toml
```

---

## Setup

### Prerequisites

- Python 3.12+
- Docker (for Postgres, optional for Phase 0)
- Windows or macOS (tested on Windows 11)

### Install

```bash
git clone https://github.com/Hussain-1366/82-0.git
cd 82-0

pip install -e ".[dev]"
```

### Configure environment

```bash
cp .env.example .env
```

At minimum, fill in `ALERT_TELEGRAM_TOKEN` and `ALERT_TELEGRAM_CHAT_ID` if you want alerts. Everything else has sensible defaults.

---

## Running the live pipeline

### Check that everything works first

```bash
python -m nba_live.cli check
```

This verifies: CDN connectivity, box score/play-by-play fetches, Telegram delivery, model load + dummy prediction, and folder write access.

### See tonight's schedule and prediction status

```bash
python -m nba_live.cli status
```

### Update feature state from archived games

```bash
python -m nba_live.cli update_state
```

Finds all finalized games in the archive that haven't been applied yet, updates Glicko ratings and Four Factors EWMA for each team in chronological order, and writes the result atomically. Fully idempotent — running it twice does nothing the second time.

### Backfill missed games

```bash
python -m nba_live.cli backfill --date 2026-10-20
```

### Start the live worker

```bash
# Runs in foreground
python -m nba_live.cli run

# Or with the PowerShell supervisor (auto-restart on crash, detached)
.\scripts\run_worker.ps1 -Detached
.\scripts\run_worker.ps1 -Status
.\scripts\run_worker.ps1 -Stop
```

---

## How the live pipeline works

The pipeline runs a single asyncio event loop with two types of tasks:

**Discovery loop** (every 60s): Fetches the scoreboard, discovers today's games, spawns a poller task for each new game.

**Per-game pollers**: Each game moves through a state machine:
- `SCHEDULED` → polls box score every 60s, freezes predictions at T-20 and T-5, alerts if T-5 arrives with no prediction
- `LIVE` → polls box score + play-by-play every 15s (with ±2s jitter)
- `FINAL_PENDING` → polls every 60s, requires 3 consecutive unchanged hash polls (~3 minutes) before writing the forced-final copy and marking the game done
- `FINALIZED` → runs `update_state`, task exits

**Archive deduplication**: Every payload is written as gzip JSON, keyed by `SHA-256(canonical_payload)`. If the content hasn't changed since the last write, nothing is written. This survives `kill -9` — on restart, the disk is scanned and the in-memory hash cache is rebuilt.

**Prediction immutability**: Predictions are keyed on `(game_id, kind)`. Once written, a second file is never created for the same key — not even under a new model version. The model version (`sha256(model.joblib + scaler.joblib)[:8]`) and git SHA are stored as metadata.

---

## Key design decisions

**Why Logistic Regression instead of XGBoost?**  
I tested XGBoost extensively (tuned with randomized search, walk-forward CV). It produced virtually identical log loss. The linear model is faster, fully explainable, and the coefficients directly tell you how each feature affects predictions. No SHAP values needed.

**Why file-based state instead of Postgres for Phase 0?**  
Local Postgres was offline, and I needed predictions running for opening night. All state lives in `data/feature_state.json` with atomic writes. The architecture is designed so Phase 1 can migrate to Postgres without changing the prediction logic.

**Why a hand-rolled Glicko-2 implementation?**  
The only PyPI `glicko2` package is unmaintained. More importantly, rolling our own means we can add margin-of-victory weighting later without fighting someone else's API.

**Why not scrape injury data?**  
The NBA's official injury report is notoriously slow and inconsistently formatted. Adding unreliable features that might introduce subtle lookahead leakage isn't worth it at this stage. The model already captures rest effects through `rest_days`.

---

## Tests

```bash
# Full suite (55 tests)
python -m pytest

# Parity test — verifies the frozen model/scaler matches training-time outputs
python -m pytest tests/test_model_parity.py -v

# Immutability + tip-off guard
python -m pytest tests/test_immutable_predictions.py -v

# Final stability rule (3-poll convergence)
python -m pytest tests/test_final_stability.py -v
```

---

## What's next (Phase 1)

- Migrate live state to Postgres (tables already designed, migrations written)
- Post-game evaluation: log loss, Brier score, calibration plots
- In-game win probability model (separate from pregame model)
- Next.js dashboard for live game tracking
- Injury/availability features (if a reliable source emerges)

---

## Tech stack

| Layer | Technology |
|---|---|
| Language | Python 3.12 |
| Live ingestion | asyncio, httpx, tenacity |
| Modeling | scikit-learn, pandas, scipy |
| API | FastAPI, Uvicorn |
| Database | PostgreSQL 16 (via SQLAlchemy + psycopg3) |
| Migrations | Alembic |
| Config | pydantic-settings |
| Logging | structlog |
| Testing | pytest, pytest-asyncio |
| Containerization | Docker Compose |
| Alerts | Telegram Bot API |
