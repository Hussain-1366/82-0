# NBA Intelligence Platform — Scoped Build Plan

## 0. Read this first

The original vision (8 modules, latent chemistry/coaching embeddings, Monte Carlo
championship sims, full explainability stack) is a multi-quarter research-team
project, not a portfolio build. This plan keeps the ambition but reshapes it into
something an intermediate developer can actually finish, actually validate
correctly, and actually defend in an interview.

**Two decisions to make before writing any code:**

1. **This forks your existing roadmap.** You already have an agreed Phase 1
   (World Cup app → Node/Express/Postgres backend). This project is a different
   stack (Python/FastAPI/ML) and a different skillset. Decide on purpose:
   replace the roadmap, or park this until Phase 1–3 land. Don't run both in
   parallel — that's how neither finishes.
2. **Skill gap comes before data.** Gradient boosting, walk-forward
   validation, and basic Bayesian updating are things you haven't touched yet.
   Before this touches NBA data, spend a week on a small/clean dataset (e.g.
   Kaggle Titanic → then a small sports dataset) practicing exactly the
   validation discipline this project depends on. Skipping this is the single
   biggest failure mode.

---

## 1. What actually gets built (v1 scope)

One rating system + one gradient-boosted model, rigorously validated,
honestly benchmarked, with a good explainability UI on top. That's it for v1.
Everything else in the original vision is postponed or cut — see §5.

**v1 pipeline:**

```
Historical game data
      ↓
Elo / Glicko-2 rating engine (updates per game — this is your
"continuous learning," almost for free, fully interpretable)
      ↓
Feature store (Postgres table: team_game_features)
  - Elo/Glicko rating (both teams)
  - Four Factors (eFG%, TOV%, ORB%, FTr) — rolling, EWMA-weighted
  - Rest days / back-to-back / travel
  - Home/away
      ↓
LightGBM classifier → win probability
LightGBM regressor  → point differential
      ↓
SHAP → per-prediction explainability
      ↓
FastAPI + simple frontend showing prediction + why
```

Modules talk to each other **only through the feature store table**, not
directly. This is a modular monolith (one FastAPI app, cleanly separated
internal modules) — not microservices. Microservices here is a well-known way
to burn a month on orchestration instead of ML.

---

## 2. Data

| Source | Use | Caveat |
|---|---|---|
| `nba_api` (unofficial stats.nba.com wrapper) | Games, box scores | Rate-limited, breaks without notice — cache aggressively |
| `balldontlie.io` | Simpler backup source | Less granular but stable |
| Kaggle historical NBA dumps | Bulk backfill | Fine for training, not live |
| Official NBA injury report (PDF) | Injury status | Needs a parser, daily |
| Basketball-Reference | Avoid for anything beyond light manual lookups | ToS prohibits automated scraping — real exposure if this ever becomes commercial |

**Explicitly not available to you for free, ever, at this budget:** play-by-play
detail, player tracking, shot-location/zone data, switching frequency. Delete
these from scope — don't "defer" them, since there's no free path to them at all.

**Storage:** PostgreSQL. Add TimescaleDB only if you actually need efficient
time-series queries on rating-over-time; a plain indexed table is fine at this
scale. Skip Redis for v1 — no live-serving use case yet.

---

## 3. Validation (non-negotiable)

**Walk-forward validation by season.** Train on seasons N and earlier, test on
season N+1, roll forward. A random train/test split leaks future information
into ratings and inflates accuracy — this is the single most common mistake in
sports-prediction portfolios, and it's the first thing a technical reviewer
will check for.

Report:
- Log loss and Brier score for win probability (not just accuracy)
- Calibration plots
- **Performance vs. Vegas closing lines** — beating Vegas is genuinely hard,
  so "how close to Vegas" is an honest, credible benchmark to report instead
  of an inflated accuracy number.

---

## 4. Milestones

- **M1 (2–3 wks):** Data pipeline + Elo/Glicko ratings + LightGBM win
  predictor, backtested with correct walk-forward validation. This alone is a
  legitimate, finished portfolio piece.
- **M2 (2 wks):** SHAP explainability + clean API/UI showing the "why" behind
  each prediction. This is your actual differentiator — most public NBA
  prediction tools are black boxes.
- **M3 (2–3 wks):** Injury-adjustment and rest/travel features layered onto
  the *same* feature store, evaluated independently before/after to show
  measured impact.
- **M4 (2 wks):** Monte Carlo season simulator (playoff/championship
  probability) on top of the M1 model.
- **M5 (only if time/interest remains):** Rookie projection (hierarchical
  Bayesian regression, not embeddings — dataset is too small ~900 rookies
  over 15 years for anything else), lineup-continuity features folded into
  the existing feature store.

**Stop and report numbers after every milestone.** "I tested five hypotheses
for improving the baseline and can tell you exactly which helped and by how
much" is a stronger interview answer than "I built eight modules."

---

## 5. Cut from v1 — and why

| Cut | Reason |
|---|---|
| Coaching model as a learned embedding | No ground-truth label; you'd be training a vector to absorb residual signal and calling it "coaching philosophy" |
| Chemistry as a learned embedding | Same issue — fold continuity/returning-minutes % in as plain *features* into the boosted-tree model instead |
| Rookie projection via similarity embeddings | ~900 total rookies over 15 years is too small for embeddings; use shrinkage/hierarchical Bayesian regression instead |
| True online/incremental learning | Scheduled nightly retrain + Bayesian rating updates get ~95% of the benefit with a fraction of the complexity |
| Computer vision / player tracking / passing networks | No free data source exists — not a "later," a "never at this budget" |
| Multi-agent reasoning, NL querying | Pure scope creep for v1; revisit only if the platform has real users |
| Microservices architecture | Solo project — orchestration overhead isn't worth it |

---

## 6. Biggest risks (ranked)

1. **Skill gap** — none of the core techniques (gradient boosting, walk-forward
   CV, Bayesian updating) are practiced yet; budget real learning time before
   touching NBA data.
2. **Data fragility** — unofficial APIs breaking, ToS gray zones on scraping.
3. **Weak signal in chemistry/coaching** if you add them anyway — the
   boosted-tree baseline may simply outperform the "sophisticated" version,
   which is a valid finding but a scope trap if unbudgeted for.
4. **Scope creep killing shipping** — the biggest risk of all. An unfinished
   20-module vision is worth less than a finished, honestly-benchmarked
   two-week baseline.

---

## 7. What "done" looks like for v1

A working FastAPI service that: ingests historical games, maintains live
Elo/Glicko ratings, predicts win probability and point differential via
LightGBM, explains each prediction with SHAP, was validated with correct
walk-forward splits, and reports honest performance against Vegas closing
lines — with a simple frontend to demo it. That's a real, defensible,
finished system, and everything else in the original vision hangs off it as
optional add-ons, not prerequisites.
