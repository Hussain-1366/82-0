# NBA Live Data Pipeline: Implementation Plan

> Handoff document for the coding agent. Read sections 1-3 fully before writing any code. Work phase by phase (section 14). Do not start a phase until the previous phase's acceptance criteria pass.

---

## 1. Project context

**Project:** "82-0", an NBA game outcome prediction system.

**Existing assets (already built, in this repo; inspect them first):**
- A Logistic Regression baseline (Fold 5) used as the benchmark and in the live prediction script `predict_date.py`.
- 9 features, scaled with `StandardScaler`:
  - `delta_glicko_rating`, `home_glicko_rating`, `away_glicko_rating`
  - `delta_ewma_efg`, `delta_ewma_tov`, `delta_ewma_oreb`, `delta_ewma_ftr` (EWMA of the Four Factors)
  - `home_rest_days`, `away_rest_days`
- Target: probability that the **home** team wins. Convention: `delta = home - away`. Confirm this in the training code and keep it identical in live code.
- Backtest log loss is about 0.614-0.618. The live system exists to measure true out-of-sample performance.

**The regular season starts imminently.** This subsystem must be capturing data from the first live game.

**What we are building:** a reliable, low-latency (10-30 s) ingestion pipeline that:
1. Discovers each day's games.
2. Records live game state, play-by-play, and every player's box score stats over time.
3. Stores everything in Postgres, with a replayable raw archive on disk.
4. After each game finishes, updates the team feature state (Glicko, EWMA) used by the prediction model.
5. Freezes a timestamped pregame prediction before each tip-off and evaluates it after the final.
6. Exposes clean tables/views a future dashboard (Next.js) and a future in-game win-probability model can consume.

## 2. Rules for the agent

1. **Never assume field names.** The NBA endpoints are unofficial. Before writing a parser, fetch a real payload, save it under `tests/fixtures/`, and write the parser against it. Field names in this document are expected shapes, not guarantees.
2. **Reuse, don't reimplement.** Glicko and EWMA logic already exists in the repo. Import it. If it is entangled with training code, refactor it into a shared module without changing its numerical behavior, and add a regression test proving identical outputs on known inputs.
3. **Idempotency everywhere.** Re-running any ingestion step on the same data must not create duplicates or change results.
4. **Raw before derived.** Every fetched payload is archived to disk (on change) before parsing. A parser bug must never cause data loss.
5. **All timestamps stored in UTC** (`timestamptz`). Game dates are also stored as the US Eastern calendar date because that is how the NBA schedules.
6. **Fail loudly, recover quietly.** Retry transient errors with backoff; alert on persistent ones; never crash the whole worker because one game failed.
7. **Ask the owner** (do not guess) when a decision in section 15 is unresolved and blocks you.
8. Keep each phase small and shippable. Prefer boring, well-known libraries.

## 3. Scope

**In scope:** ingestion, storage, replay, post-game feature updates, pregame prediction logging, evaluation, monitoring, deployment.

**Out of scope for now (design hooks only):** in-game win-probability model, the Next.js dashboard, injury/availability features, betting-odds data.

## 4. Architecture

```
 [NBA CDN live endpoints] ──poll──▶ [Fetcher: httpx, retries, rate limit]
 (scoreboard / boxscore /                      │
  play-by-play / schedule)                     ├──▶ [Raw archive: gz JSON on disk, on-change only]
                                               ▼
                                     [Parsers (pure functions)]
                                               ▼
                                  [Postgres: normalized tables]
                                               │
        ┌──────────────────────────────────────┼───────────────────────────┐
        ▼                                      ▼                           ▼
 [Post-game job]                     [Pregame prediction job]      [Views for dashboard /
 verify final → update               freeze prediction at          future live-WP model]
 Glicko + EWMA state                 T-minus N min
        │                                      │
        └──────────────▶ [Evaluation job: log loss, Brier, accuracy] ◀─────┘

 [Heartbeat + alerts (Discord/Telegram webhook)] observes everything
```

Single long-running Python process (asyncio) with a scheduler. No microservices.

## 5. Tech stack and repo layout

**Stack:** Python 3.11+, `httpx` (async), `psycopg[binary]` v3 (pool), `pydantic-settings`, `tenacity`, `structlog`, `pytest`, `pytest-asyncio`. Plain numbered SQL migrations with a tiny runner (no ORM). Docker Compose for local Postgres and the worker.

**Layout (adapt to the existing repo; do not break existing scripts):**

```
nba_live/
  config.py              # pydantic-settings, all env vars
  clock.py               # ISO-8601 duration → seconds ("PT05M23.00S")
  http.py                # shared httpx client, headers, retries, rate limiter
  sources/
    nba_cdn.py           # scoreboard, boxscore, playbyplay, schedule fetchers
    fallback_espn.py     # Phase 4 only
  archive.py             # gz writer, hash-based dedupe
  parsers/
    scoreboard.py  boxscore.py  playbyplay.py  schedule.py
  db/
    migrations/0001_init.sql ...
    migrate.py  repo.py  # upserts
  scheduler.py           # discovery loop + per-game pollers (state machine)
  jobs/
    postgame.py          # final verification + feature-state update
    pregame_predict.py   # freeze predictions
    evaluate.py          # log loss / Brier / accuracy
    reconcile.py         # next-morning correction pass
  alerts.py              # webhook notifier + heartbeat
  cli.py                 # entrypoints: run, replay, simulate, backfill, migrate
tests/
  fixtures/              # real recorded payloads
  test_*.py
docker-compose.yml  Dockerfile  .env.example  README.md
```

## 6. Data sources

Primary: the NBA's public CDN "liveData" JSON. The `nba_api` Python package wraps these under `nba_api.live.nba.endpoints` (`scoreboard`, `boxscore`, `playbyplay`). **Prefer calling the CDN URLs directly with `httpx`** (fewer dependencies, full control of headers/timeouts), but `nba_api` is a useful reference for payload shapes.

Expected URLs (verify they respond before building on them):

| Purpose | URL |
|---|---|
| Today's scoreboard | `https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json` |
| Box score | `https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{gameId}.json` |
| Play-by-play | `https://cdn.nba.com/static/json/liveData/playbyplay/playbyplay_{gameId}.json` |
| Full season schedule | `https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json` |

Request headers: a realistic `User-Agent`, `Referer: https://www.nba.com/`, `Origin: https://www.nba.com`, `Accept: application/json`. Timeout about 10 s.

**Expected shapes (verify against real payloads):**
- Game IDs are 10-digit strings (e.g., `0022500976`). Keep as `text`, never integers (leading zeros). Prefix `002` = regular season; the next two digits = season start year (`26` for 2026-27).
- Scoreboard: `scoreboard.games[]` with `gameId`, `gameStatus` (1 = scheduled, 2 = live, 3 = final), `gameStatusText`, `period`, `gameClock`, `gameTimeUTC`, `homeTeam` / `awayTeam` (`teamId`, `teamTricode`, `score`).
- Box score: `game.homeTeam.players[]` and `game.awayTeam.players[]`, each with `personId`, `name`, `starter`, `oncourt`, `status`, and `statistics` (minutes as ISO duration, points, rebounds total/offensive/defensive, assists, steals, blocks, turnovers, personal fouls, FG/3P/FT made and attempted, plus/minus). Team-level `statistics` also present. Inactive players may be listed separately.
- Play-by-play: `game.actions[]` with `actionNumber`, `clock`, `period`, `teamId`, `personId`, `actionType`, `subType`, `description`, `scoreHome`, `scoreAway`, shot location (`x`, `y`), `shotResult`, `timeActual`.
- Upcoming games may return an empty box score or a 403/404. Treat as "not available yet", not an error.

**Fallback (Phase 4):** ESPN's public JSON, or a paid API (API-Sports, BallDontLie), behind a `Source` interface so the scheduler does not care where data comes from.

**Compliance note:** these endpoints are unofficial. Keep request volume modest, identify the client honestly where possible, and revisit licensing before any public or commercial dashboard.

## 7. Data model (Postgres)

Write as `0001_init.sql`. Adjust types after inspecting real payloads.

```sql
create table teams (
  team_id bigint primary key, tricode text not null, name text
);

create table players (
  person_id bigint primary key, name text, first_seen_at timestamptz default now()
);

create table games (
  game_id text primary key,
  season int not null,                 -- start year, e.g. 2026
  game_type text,                      -- regular / playoffs / cup / etc.
  game_date_et date not null,
  tip_utc timestamptz,
  home_team_id bigint references teams,
  away_team_id bigint references teams,
  status smallint not null default 1,  -- 1 scheduled, 2 live, 3 final
  period smallint, clock_seconds int,
  home_score int, away_score int,
  final_at timestamptz,
  finalized boolean default false,     -- true once post-game verification passed
  updated_at timestamptz default now()
);
create index on games (game_date_et);

-- Time series of every player's stats. Row written only when the stat tuple changes.
create table player_stat_snapshots (
  game_id text references games, person_id bigint references players,
  team_id bigint references teams,
  captured_at timestamptz not null,
  period smallint, clock_seconds int,
  starter boolean, on_court boolean, status text,
  seconds_played int, pts int, reb int, oreb int, dreb int, ast int, stl int, blk int,
  tov int, pf int, fgm int, fga int, fg3m int, fg3a int, ftm int, fta int, plus_minus numeric,
  stat_hash text not null,
  primary key (game_id, person_id, captured_at)
);
create index on player_stat_snapshots (game_id, captured_at);

-- Team-level snapshots (same idea, on change only).
create table team_stat_snapshots (
  game_id text references games, team_id bigint references teams,
  captured_at timestamptz not null, period smallint, clock_seconds int,
  stats jsonb not null,
  primary key (game_id, team_id, captured_at)
);

create table play_by_play (
  game_id text references games, action_number int,
  period smallint, clock_seconds int,
  team_id bigint, person_id bigint,
  action_type text, sub_type text, description text,
  score_home int, score_away int, shot_result text,
  x numeric, y numeric, time_actual timestamptz,
  first_seen_at timestamptz default now(),
  raw jsonb,
  primary key (game_id, action_number)
);

-- Verified final box scores (source of truth for feature updates).
create table player_game_final (
  game_id text references games, person_id bigint references players, team_id bigint,
  stats jsonb not null, primary key (game_id, person_id)
);
create table team_game_final (
  game_id text references games, team_id bigint references teams,
  is_home boolean not null,
  stats jsonb not null,                -- must include all raw components needed for Four Factors
  primary key (game_id, team_id)
);

-- Feature state after each finalized game. Schema-agnostic on purpose.
create table team_feature_state (
  team_id bigint references teams, as_of_game_id text references games,
  as_of_utc timestamptz not null,
  state jsonb not null,                -- e.g. {"glicko":..., "rd":..., "ewma_efg":...}
  primary key (team_id, as_of_game_id)
);

create table predictions (
  prediction_id bigserial primary key,
  game_id text references games, kind text not null default 'pregame',
  model_version text not null, made_at timestamptz not null default now(),
  features jsonb not null,             -- raw (unscaled) feature values used
  home_win_prob double precision not null,
  unique (game_id, kind, model_version)   -- frozen: never overwritten
);

create table ingest_log (
  id bigserial primary key, at timestamptz default now(),
  endpoint text, game_id text, ok boolean, http_status int,
  latency_ms int, changed boolean, error text
);

create table heartbeat (component text primary key, last_ok_at timestamptz, note text);
```

**Views to create:**
- `v_live_games`: live games with current score, period, clock.
- `v_player_latest`: the latest snapshot per player per game.
- `v_prediction_eval`: predictions joined to final results, with per-game log loss, Brier score, and correctness.

## 8. Worker design

### 8.1 Archive (`archive.py`)
- Path: `archive/{yyyy-mm-dd}/{game_id}/{endpoint}/{utc_timestamp}.json.gz`.
- Compute a SHA-256 of the canonicalized payload; write only if it differs from the last stored hash for that (game, endpoint).
- Archive scoreboard on change, box score on change, and play-by-play **on change only**. Play-by-play is large, so for storage economy also guarantee one archived copy at final.
- The archive is the replay source (section 13).

### 8.2 Discovery loop
- On startup and then every 60 s: fetch the scoreboard (and the schedule once per day) to get the day's games. Upsert into `games`.
- Cover the ET-day boundary: poll the scoreboard for both "today" and "yesterday" ET until all of yesterday's games are `finalized`.
- Per-game state machine:

```
SCHEDULED ──(status=2)──▶ LIVE ──(status=3)──▶ FINAL_PENDING ──(verified)──▶ FINALIZED
```

### 8.3 Per-game behavior
- **SCHEDULED:** no polling of detail endpoints until roughly T-90 min (inactives and lineups appear). Poll box score every 60 s from then, to capture inactives/availability. At `T - PREGAME_FREEZE_MINUTES` trigger the pregame prediction job (section 10).
- **LIVE:** poll play-by-play and box score every `LIVE_POLL_SECONDS` (default 15, jittered ±2 s). Play-by-play: upsert actions by `(game_id, action_number)`. Box score: compute a stat hash per player; insert a snapshot row only when it changes. Update `games` score/period/clock from each response.
- **FINAL_PENDING:** after status = 3, keep polling the box score every 60 s until the payload hash is unchanged for 3 consecutive polls (stat corrections happen after the horn). Then fetch play-by-play one last time, archive both, write `player_game_final` and `team_game_final`, set `finalized = true`, and enqueue the post-game job.
- Games that go to overtime, get delayed, or are postponed must not break the machine: status 1 → 1 for a long time is fine; never assume a fixed duration.

### 8.4 Concurrency and rate limiting
- One asyncio task per active game plus the discovery task. Global limit of about 4 concurrent requests, a small per-host token bucket (about 5 req/s). A 10-game night at 15 s intervals is about 1.5 req/s.
- Jitter all intervals to avoid synchronized bursts.

### 8.5 Error handling
- Retry on network errors, 5xx, and 429 with exponential backoff plus jitter (`tenacity`; max about 5 tries per cycle). On 429/403 back off harder (≥ 60 s) and alert.
- 404/403/empty body on an upcoming game = "not yet available", log at debug.
- A parser exception on a payload: archive it, log it with the game ID, increment a counter, continue with other games. Alert when the counter passes a threshold.
- Every request writes one `ingest_log` row (consider sampling live-poll rows to limit growth, but always log failures).
- Graceful shutdown: finish the in-flight write, then exit. The process must be safe to `kill -9` and restart: all state is reconstructible from the DB.

### 8.6 Time handling
- Parse ISO-8601 durations in `clock.py` (`"PT05M23.00S"` → 323 s) with unit tests including edge cases (`PT00M00.00S`, empty, overtime periods 5+).
- Store `tip_utc` from `gameTimeUTC`; derive `game_date_et` using `zoneinfo("America/New_York")`.

## 9. Post-game jobs

### 9.1 Feature-state update (`jobs/postgame.py`), the most important job
For each newly `finalized` game, in chronological order:
1. Load both teams' previous `team_feature_state`.
2. Compute the new Glicko ratings using the **existing** Glicko implementation and the game result.
3. Compute the new EWMA values for efg, tov, oreb, ftr from `team_game_final` raw components, using the **existing** EWMA definitions (same alpha, same opponent-adjusted/differential handling as in training).
4. Write new `team_feature_state` rows (never overwrite older rows; state is versioned by `as_of_game_id`).
5. Must be idempotent and ordered: if two games finish out of order, recompute from the earliest affected game.

**Season-start handling (decide with the owner, section 15):**
- Glicko: carry over end-of-last-season ratings, typically regressed toward the mean. Replicate whatever the training pipeline did at season boundaries.
- EWMA: define a cold-start rule for the first games (carry over, or shrink toward league average). Document the choice.
- `rest_days`: the training data included 150+ day offseason gaps, which inflated the scaler's std (~20). Live code must compute `rest_days` the **same way as training** for consistency with the fitted scaler. Add a clearly marked TODO for a later capped/back-to-back version, which would require retraining.

### 9.2 Reconcile (`jobs/reconcile.py`)
Runs once each morning (e.g., 06:00 ET): re-fetch final box scores for the previous day's games, compare against stored finals, and if anything differs, update the final tables, recompute downstream feature state from that game forward, and alert.

## 10. Prediction logging and evaluation

**Pregame freeze (`jobs/pregame_predict.py`):**
- Trigger at `tip_utc - PREGAME_FREEZE_MINUTES` (default 20). On worker startup, also run for any game in the next 24 h that has no prediction yet and has not tipped off.
- Build the 9 features from `team_feature_state` and the schedule (rest days), apply the saved scaler, call the saved model, and insert one `predictions` row with the raw feature values, `model_version` (e.g., git SHA + model file hash), and the probability.
- The `unique (game_id, kind, model_version)` constraint makes predictions immutable. Never update a frozen prediction.
- Refactor so `predict_date.py` and this job share a single feature-building function (no duplicated logic).

**Evaluation (`jobs/evaluate.py`):** after each game is finalized, compute log loss, Brier score, and accuracy per game, plus running season totals and a calibration table (10 probability bins). Expose as `v_prediction_eval` and a daily summary message.

## 11. Configuration (`.env.example`)

```
DATABASE_URL=postgresql://nba:nba@localhost:5432/nba
ARCHIVE_DIR=./archive
LIVE_POLL_SECONDS=15
SCOREBOARD_POLL_SECONDS=60
PRETIP_POLL_START_MINUTES=90
PREGAME_FREEZE_MINUTES=20
FINAL_STABLE_POLLS=3
HTTP_TIMEOUT_SECONDS=10
MAX_CONCURRENCY=4
ALERT_WEBHOOK_URL=
ALERT_NO_DATA_MINUTES=5
MODEL_PATH=...            # existing trained LR + scaler
LOG_LEVEL=INFO
```

## 12. Observability and alerting

- Structured JSON logs with `game_id`, `endpoint`, `latency_ms`.
- Update the `heartbeat` table for each component every cycle.
- Alert (webhook) when:
  - A game is live and no successful fetch for `ALERT_NO_DATA_MINUTES`.
  - Repeated 403/429 responses.
  - Parser failures exceed a threshold.
  - A game is `FINAL_PENDING` for more than 30 minutes.
  - A scheduled game has no prediction at T-5 min.
  - The reconcile job finds differences.
- Daily summary message: games seen / finalized, predictions logged, running log loss and accuracy.
- Provide a `cli.py status` command printing current games, states, last fetch ages, and counts.

## 13. Testing strategy

1. **Parser unit tests** against real fixtures (scheduled, live mid-game, final, overtime game, game with inactives).
2. **Idempotency tests:** ingest the same fixture twice and assert identical row counts.
3. **Replay:** `cli.py replay --from archive/...` re-parses archived payloads into an empty DB and must reproduce the same tables.
4. **Simulation mode (essential, because live games cannot be summoned for testing):** `cli.py simulate --game <archive dir> --speed 20` starts a local mock HTTP server that serves archived payloads progressively as if the game were being played. Point the worker at it via a configurable base URL and verify the full state machine (scheduled → live → final → finalized) end to end.
5. **Regression test** for Glicko/EWMA: known inputs yield the same outputs as the training code.
6. **Prediction parity test:** the live feature builder, given historical state, reproduces the stored test-set probabilities for the Fold 5 example game (MIN @ OKC, 2026-03-15, `0022500976`, expected home win probability about 0.6825).
7. **Fixture bootstrap:** try fetching a completed 2025-26 game from the CDN. If it is not served, capture fixtures from the first live night in Phase 0.

## 14. Phased plan

### Phase 0: Capture-only (target: done before the first tip-off)
**Goal:** do not lose a single game's data.
- [ ] Project skeleton, `config.py`, `http.py`, `clock.py`, `archive.py`.
- [ ] Discovery loop on the scoreboard; per-game polling of box score + play-by-play; write gz archives on change. **No database required yet.**
- [ ] Run under a supervisor (`docker compose` with `restart: unless-stopped`, or systemd) on an always-on machine.
- [ ] Freeze pregame predictions for the night's slate by calling the existing `predict_date.py` and writing results to a timestamped JSON/CSV **before tip-off**.
- [ ] Minimal heartbeat/alert: webhook ping if nothing fetched for 5 minutes while a game is live.

**Acceptance:** during the first live game, archive files appear continuously; after the final, there is a final box score and play-by-play archive; a pre-tip prediction file exists with a timestamp earlier than the tip.

### Phase 1: Database and normalized ingestion (target: days 1-2)
- [ ] Docker Compose Postgres, migration runner, `0001_init.sql`.
- [ ] Parsers and repo upserts for games, play-by-play, player/team snapshots.
- [ ] Per-game state machine (section 8.3), including the FINAL_PENDING stability check and final tables.
- [ ] `replay` command; backfill the first night's archives to verify.
- [ ] Idempotency and parser tests with real fixtures.

**Acceptance:** replaying a full archived game yields the same rows as the live run; running ingestion twice creates no duplicates; `v_live_games` and `v_player_latest` return sensible data during a live game.

### Phase 2: Feature-state updates, prediction logging, evaluation (days 2-5)
- [ ] Refactor Glicko/EWMA/feature building into a shared module with regression tests.
- [ ] `postgame.py` writing `team_feature_state` in order and idempotently.
- [ ] `pregame_predict.py` writing immutable `predictions` rows; startup catch-up logic.
- [ ] `evaluate.py`, `v_prediction_eval`, daily summary.
- [ ] Prediction parity test (section 13.6).

**Acceptance:** after a night of games, feature state for every team that played is updated; the next day's predictions use the updated state; evaluation view shows log loss and accuracy for completed games.

### Phase 3: Reliability and polish (week 2)
- [ ] `simulate` mode and an end-to-end test.
- [ ] Morning `reconcile` job.
- [ ] Complete alert set and `status` command.
- [ ] Nightly `pg_dump` plus archive sync to off-machine storage.
- [ ] Storage review: measure archive and DB growth per night; tune the snapshot-on-change rules.

**Acceptance:** a simulated game passes end to end in CI; killing the worker mid-game and restarting loses no more than one poll interval of data.

### Phase 4: Resilience extras
- [ ] `Source` interface and an ESPN (or paid API) fallback; automatic failover when the primary fails N times.
- [ ] Optional: managed Postgres (Supabase) if remote dashboard access is needed. Watch free-tier size limits; the on-change snapshot design keeps the DB small.

### Phase 5: Future (design hooks only)
- In-game win-probability model trained on historical play-by-play: features such as score margin, time remaining, possession, and the pregame log-odds as a prior. Needs a historical play-by-play backfill (`cli.py backfill`).
- Availability/injury features derived from stored inactives and minutes data.
- Dashboard: Next.js reading `v_live_games` and prediction views (Supabase Realtime or Postgres `LISTEN/NOTIFY` for live updates).

## 15. Open decisions (ask the owner before finalizing)

1. **Where does the worker run?** An always-on VPS is strongly recommended; a sleeping laptop will drop games.
2. **Local Postgres vs Supabase** for the first deployment (recommendation: local Docker Postgres first).
3. **Season-start rules** for Glicko carryover/regression and EWMA cold start. Match the training pipeline.
4. **Pregame freeze time** (default T-20 min) and whether to also store a later "closer to tip" prediction as a second, separately labeled row.
5. **Alert channel** (Discord vs Telegram vs email).
6. **Model versioning scheme** for `model_version`.

## 16. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Unofficial endpoint changes or blocks requests | Archive raw payloads; fallback source; alerts on 403/429; modest request rate |
| Cloud IPs blocked | Test from the deployment host in Phase 0; use a different host/region if needed |
| Parser breaks on an unexpected payload | Raw archive + replay command; failures isolated per game |
| Post-final stat corrections | FINAL_PENDING stability check + morning reconcile |
| Live features drift from training definitions | Shared feature module, parity test, regression tests |
| Storage growth | On-change snapshots only; play-by-play upserts instead of full snapshots; gz archives; monitor per-night growth |
| Missing a game while the worker is down | Startup catch-up: re-discover today's games, fetch finals for any non-finalized completed games; play-by-play can be re-fetched after the fact (in-progress snapshots cannot) |

## 17. Definition of done (v1)

- Every NBA game is discovered, tracked live, and finalized without manual intervention.
- Per-player stat time series, full play-by-play, and verified final box scores are stored and replayable.
- Team feature state updates automatically after each final.
- A frozen pregame prediction exists for every game before tip-off, and evaluation metrics update after each final.
- The system survives restarts, alerts on failure, and has tests including a simulated end-to-end game.
