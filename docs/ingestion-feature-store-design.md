# Data Ingestion & Feature Store — Schema Design

## 1. Raw data schemas

```sql
-- Teams: static reference data
CREATE TABLE teams (
    team_id         INTEGER PRIMARY KEY,        -- nba_api team_id
    abbreviation    VARCHAR(3) NOT NULL,
    full_name       TEXT NOT NULL,
    conference      VARCHAR(4),
    division        VARCHAR(20)
);

-- Games: one row per game, immutable once final
CREATE TABLE games (
    game_id         VARCHAR(10) PRIMARY KEY,    -- nba_api GAME_ID
    game_date       DATE NOT NULL,
    season          VARCHAR(7) NOT NULL,         -- e.g. '2025-26'
    season_type     VARCHAR(20) NOT NULL,        -- 'Regular Season' | 'Playoffs' | 'Pre Season'
    home_team_id    INTEGER NOT NULL REFERENCES teams(team_id),
    away_team_id    INTEGER NOT NULL REFERENCES teams(team_id),
    home_score      INTEGER,                     -- NULL until final
    away_score      INTEGER,
    status          VARCHAR(20) NOT NULL DEFAULT 'scheduled',  -- scheduled|final|postponed
    ingested_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_games_date ON games (game_date);
CREATE INDEX idx_games_season ON games (season, season_type);

-- Box scores: one row per team per game (team-level, not player-level, for v1)
CREATE TABLE team_box_scores (
    game_id         VARCHAR(10) NOT NULL REFERENCES games(game_id),
    team_id         INTEGER NOT NULL REFERENCES teams(team_id),
    fgm INTEGER, fga INTEGER,
    fg3m INTEGER, fg3a INTEGER,
    ftm INTEGER, fta INTEGER,
    oreb INTEGER, dreb INTEGER,
    ast INTEGER, stl INTEGER, blk INTEGER,
    tov INTEGER, pf INTEGER,
    pts INTEGER,
    PRIMARY KEY (game_id, team_id)
);

-- Injury reports: append-only log, since status changes daily
CREATE TABLE injury_reports (
    id              BIGSERIAL PRIMARY KEY,
    report_date     DATE NOT NULL,
    team_id         INTEGER NOT NULL REFERENCES teams(team_id),
    player_id       INTEGER NOT NULL,
    player_name     TEXT NOT NULL,
    status          VARCHAR(20) NOT NULL,        -- Out|Doubtful|Questionable|Probable
    reason          TEXT,
    ingested_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (report_date, team_id, player_id)
);
```

**Why append-only for injuries, immutable for games:** injury status *changes*
day to day for the same player — you need history, not just latest state, or
you can't reconstruct "what was known before Game X" later (see §3). Games
become immutable once `status = 'final'`; never UPDATE a final game's score.

## 2. The feature store: `team_game_features`

This is the one table everything downstream reads from. One row per
(team, game) — so two rows per game, one per side.

```sql
CREATE TABLE team_game_features (
    game_id             VARCHAR(10) NOT NULL REFERENCES games(game_id),
    team_id             INTEGER NOT NULL REFERENCES teams(team_id),
    opponent_id         INTEGER NOT NULL REFERENCES teams(team_id),
    game_date           DATE NOT NULL,
    is_home             BOOLEAN NOT NULL,

    -- Rating features (as of BEFORE this game — see §3)
    glicko_rating       NUMERIC(8,3) NOT NULL,
    glicko_rd           NUMERIC(8,3) NOT NULL,   -- rating deviation (confidence)
    opp_glicko_rating   NUMERIC(8,3) NOT NULL,
    opp_glicko_rd       NUMERIC(8,3) NOT NULL,

    -- Rolling EWMA four factors (as of BEFORE this game)
    ewma_efg_pct        NUMERIC(6,4),
    ewma_tov_pct        NUMERIC(6,4),
    ewma_oreb_pct       NUMERIC(6,4),
    ewma_ftr            NUMERIC(6,4),
    opp_ewma_efg_pct    NUMERIC(6,4),
    opp_ewma_tov_pct    NUMERIC(6,4),
    opp_ewma_oreb_pct   NUMERIC(6,4),
    opp_ewma_ftr        NUMERIC(6,4),

    -- Situational
    rest_days           INTEGER,
    is_back_to_back     BOOLEAN,
    opp_rest_days       INTEGER,
    opp_is_back_to_back BOOLEAN,

    -- Label (NULL until game is final — see §3)
    won                 BOOLEAN,
    point_diff           INTEGER,

    computed_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (game_id, team_id)
);
CREATE INDEX idx_tgf_date ON team_game_features (game_date);
CREATE INDEX idx_tgf_team ON team_game_features (team_id, game_date);
```

Every feature column here is explicitly "as of before this game" — that
phrase is doing the heavy lifting for lookahead prevention (§3). The `won`
and `point_diff` columns are the label, populated only after the game
finishes, and the model must never read them as input features for the same
row (obviously) — the risk is subtler than that, and it's covered below.

## 3. Daily update job architecture

Three sequential steps, each idempotent (safe to re-run without corrupting
state), run once nightly via a scheduled job (cron or a simple APScheduler
loop inside the container — no need for Airflow at this scale).

```
┌─────────────────────┐
│ 1. Ingest new games   │  pull yesterday's completed games + box scores
│    from nba_api       │  from nba_api, upsert into games/team_box_scores
└─────────┬────────────┘
          ▼
┌─────────────────────┐
│ 2. Update ratings     │  for each newly-completed game, in chronological
│    (Glicko-2)          │  order, update both teams' Glicko rating/RD
└─────────┬────────────┘
          ▼
┌─────────────────────┐
│ 3. Compute features   │  for each team's NEXT scheduled game, snapshot
│    for upcoming games │  current rating + rolling EWMAs as of today,
│                        │  insert into team_game_features
└─────────────────────┘
```

### Step 1 — Ingestion with caching

```python
import time
import hashlib
from nba_api.stats.endpoints import leaguegamefinder
from sqlalchemy import text

CACHE_TTL_HOURS = 20  # games don't change once final; cache aggressively

def fetch_games_for_date(session, target_date, engine):
    cache_key = f"games:{target_date.isoformat()}"
    cached = get_from_cache(engine, cache_key, ttl_hours=CACHE_TTL_HOURS)
    if cached is not None:
        return cached

    # nba_api call — wrapped with retry/backoff, since rate limits are real
    for attempt in range(3):
        try:
            finder = leaguegamefinder.LeagueGameFinder(
                date_from_nullable=target_date.isoformat(),
                date_to_nullable=target_date.isoformat(),
            )
            df = finder.get_data_frames()[0]
            set_cache(engine, cache_key, df)
            return df
        except Exception as e:
            wait = 2 ** attempt * 5
            time.sleep(wait)
    raise RuntimeError(f"Failed to fetch games for {target_date} after 3 attempts")
```

A dedicated `api_cache` table (key, payload JSONB, fetched_at) backs
`get_from_cache`/`set_cache` — this is your "aggressive caching layer."
Anything already fetched today is never re-requested. Combine with a global
rate limiter (e.g. a token bucket giving nba_api ~1 request/second) wrapping
every call, regardless of cache hits/misses, so a full backfill run can't
hammer the endpoint.

### Step 2 — Glicko-2 update (idempotent)

```python
from glicko2 import Player  # or a small hand-rolled implementation

def update_ratings_for_game(session, game):
    home = get_or_create_rating(session, game.home_team_id)
    away = get_or_create_rating(session, game.away_team_id)

    home_player = Player(rating=home.rating, rd=home.rd, vol=home.vol)
    away_player = Player(rating=away.rating, rd=away.rd, vol=away.vol)

    home_won = game.home_score > game.away_score
    home_player.update_player([away.rating], [away.rd], [1 if home_won else 0])
    away_player.update_player([home.rating], [home.rd], [0 if home_won else 1])

    # Snapshot BEFORE overwriting — this row is what the feature job reads
    # for any future game, and it's what makes point-in-time queries possible
    insert_rating_history(session, game.game_id, game.game_date,
                           game.home_team_id, home.rating, home.rd)  # pre-game value
    insert_rating_history(session, game.game_id, game.game_date,
                           game.away_team_id, away.rating, away.rd)

    upsert_current_rating(session, game.home_team_id, home_player.rating, home_player.rd, home_player.vol)
    upsert_current_rating(session, game.away_team_id, away_player.rating, away_player.rd, away_player.vol)
```

**Idempotency:** re-running this for a game that was already processed must
not double-update. Guard with a `processed_games` table (`game_id PRIMARY
KEY`) checked/inserted in the same transaction as the rating update.

### Step 3 — Feature computation & safe upsert

```python
def compute_features_for_upcoming_game(session, game, as_of_date):
    team_rating = get_rating_as_of(session, game.home_team_id, as_of_date)
    opp_rating  = get_rating_as_of(session, game.away_team_id, as_of_date)
    team_ewma   = compute_ewma_four_factors(session, game.home_team_id, as_of_date)
    opp_ewma    = compute_ewma_four_factors(session, game.away_team_id, as_of_date)

    row = {
        "game_id": game.game_id, "team_id": game.home_team_id,
        "opponent_id": game.away_team_id, "game_date": game.game_date,
        "is_home": True,
        "glicko_rating": team_rating.rating, "glicko_rd": team_rating.rd,
        "opp_glicko_rating": opp_rating.rating, "opp_glicko_rd": opp_rating.rd,
        **team_ewma, **{f"opp_{k}": v for k, v in opp_ewma.items()},
    }
    upsert_feature_row(session, row)  # ON CONFLICT (game_id, team_id) DO UPDATE
```

`ON CONFLICT ... DO UPDATE` makes re-runs safe: recomputing today's features
for tomorrow's slate simply overwrites the row with the same (correct)
values, no duplicates.

## 4. Preventing lookahead bias at the database level

This is the part that actually needs enforcing structurally, not just by
discipline, because it's easy to violate by accident months from now.

**The core rule: a feature row for game X may only be computed from data with
`game_date < X.game_date` (or `<=` with a strict same-day ordering guarantee,
but `<` is safer and simpler).**

Three concrete mechanisms:

1. **Rating history table, not just "current rating."** `team_box_scores`
   and `games` are immutable/append-only, but `current_rating` is a single
   mutable row per team that changes daily — if your feature job for a past
   game (e.g. during backfill) queries `current_rating`, it'll get *today's*
   rating, not the rating as it stood before that historical game. Instead,
   keep a `rating_history` table (`team_id, as_of_game_id, game_date, rating,
   rd`) and always query it with:

   ```sql
   SELECT rating, rd FROM rating_history
   WHERE team_id = :team_id AND game_date < :target_date
   ORDER BY game_date DESC
   LIMIT 1;
   ```

   This makes "what did we know before this game" a query anyone (including
   future-you, six months in) can run and get a provably correct answer,
   rather than trusting that the pipeline was run in the right order.

2. **EWMA features computed via windowed queries bounded by date, never by
   "all rows in the table."**

   ```sql
   SELECT team_id,
          SUM(pts * POWER(0.97, days_ago)) / SUM(POWER(0.97, days_ago)) AS ewma_pts
   FROM (
       SELECT tb.*, (:target_date - g.game_date) AS days_ago
       FROM team_box_scores tb
       JOIN games g ON g.game_id = tb.game_id
       WHERE tb.team_id = :team_id
         AND g.game_date < :target_date   -- the enforcement point
   ) sub
   GROUP BY team_id;
   ```

   The `WHERE g.game_date < :target_date` clause is the actual lookahead
   guard. Put it in one shared helper function, not copy-pasted across
   scripts — a single point of enforcement is auditable, five scattered
   copies aren't.

3. **A backfill/training mode that generates features by iterating games in
   strict chronological order and never doing a single bulk "compute
   features for all historical games" query against final-state tables.**
   When you backfill 3 seasons of history for initial training, do it game
   by game, in date order, updating `rating_history` incrementally exactly
   as the live daily job would — never derive "team's rating in October" by
   running today's rating-calc algorithm over the full season's data in one
   shot, since that implicitly uses full-season information for an
   October-dated row.

**Sanity check to run before every training run:** an automated test that
picks N random rows from `team_game_features`, re-derives the same feature
values using only rows with `game_date < row.game_date`, and asserts they
match. This is cheap to write once and catches lookahead regressions
immediately if someone (including you, later) refactors the pipeline and
accidentally breaks the date boundary.

## 5. Open items for next pass

- Glicko-2 library choice: `glicko2` (PyPI) is fine for v1; hand-rolling is
  only worth it once you need Glicko variants (e.g. margin-of-victory
  weighting) it doesn't support.
- EWMA half-life (currently `0.97` per day above is illustrative) needs to be
  tuned against walk-forward validation, not guessed.
- `docker-compose.yml` (Postgres + FastAPI + pipeline worker) — ready to draft
  next if you want it before or alongside the ingestion job code.
