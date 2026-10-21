# 82-0 Logistic Regression (Baseline) — Explainability Report

This report documents the exact behavior of the Fold 5 Logistic Regression model used as the baseline benchmark and in the live prediction pipeline (`predict_date.py`). 

## 1. Raw Coefficients & Meaning

The model was trained on scaled features (StandardScaler). To understand the true effect of a feature, we translate the "scaled coefficient" back into "real-world units".

**The Intercept:** `0.2521`
* **Interpretation:** When all features are perfectly average (a scaled value of 0.0), the baseline log-odds of the home team winning is `+0.2521`. Translating this to probability ($1 / (1 + e^{-0.2521})$), a perfectly average home team playing a perfectly average away team has a **56.26% chance to win**. This elegant mathematical constant precisely captures the inherent **Home Court Advantage** in the NBA.

| Feature | Scaled Coef | Scaler Mean | Scaler Std | Effect per 1 Real-World Unit |
|---------|-------------|-------------|------------|------------------------------|
| `delta_glicko_rating` | 0.2670 | -2.32 | 163.35 | **+0.0016** log-odds per 1 point gap |
| `home_glicko_rating` | 0.2437 | 1500.96 | 113.80 | **+0.0021** log-odds per 1 point |
| `delta_ewma_efg` | 0.1847 | 0.00 | 0.0287 | **+0.0643** log-odds per +0.01 (1%) |
| `away_glicko_rating` | -0.1399 | 1503.28 | 113.54 | **-0.0012** log-odds per 1 point |
| `delta_ewma_tov` | -0.0757 | 0.00 | 0.0145 | **-0.0521** log-odds per +0.01 (1%) |
| `delta_ewma_oreb` | 0.0489 | 0.00 | 0.0358 | **+0.0137** log-odds per +0.01 (1%) |
| `away_rest_days` | -0.0431 | 3.27 | 20.15 | **-0.0021** log-odds per 1 rest day |
| `delta_ewma_ftr` | 0.0245 | 0.00 | 0.0359 | **+0.0068** log-odds per +0.01 (1%) |
| `home_rest_days` | 0.0231 | 3.33 | 19.78 | **+0.0012** log-odds per 1 rest day |

*(Note: The standard deviation for `rest_days` is heavily inflated to ~20 because it includes the 150+ day offseason gaps for the first games of the season, making the scaled unit mathematically compressed.)*

## 2. Relative Importance Ranking

By ranking the absolute value of the **scaled coefficients**, we can see a fair apples-to-apples comparison of which features actually shift predictions the most across a typical NBA season.

1. **`delta_glicko_rating`** (coef = +0.2670) — The single largest driver; a larger Glicko rating gap between the home and away teams shifts the prediction the most, all else equal.
2. **`home_glicko_rating`** (coef = +0.2437) — The absolute quality of the home team is highly predictive on its own.
3. **`delta_ewma_efg`** (coef = +0.1847) — Effective Field Goal % differential is by far the most important of the Four Factors.
4. **`away_glicko_rating`** (coef = -0.1399) — The absolute quality of the away team reduces the home win probability.
5. **`delta_ewma_tov`** (coef = -0.0757) — Turnover differential is the second most important Four Factor (negative, because higher TOV% hurts).
6. **`delta_ewma_oreb`** (coef = +0.0489) — Offensive rebound differential is the third most important factor, offering a modest positive lift.
7. **`away_rest_days`** (coef = -0.0431) — The away team's rest provides a small penalty to the home team's chances.
8. **`delta_ewma_ftr`** (coef = +0.0245) — Free Throw Rate differential is the weakest of the Four Factors.
9. **`home_rest_days`** (coef = +0.0231) — The home team's rest provides a very small lift to their own chances.

## 3. Step-by-Step Probability Computation

We can trace the exact arithmetic for a real game from the Fold 5 test set: **MIN @ OKC on March 15, 2026** (Game ID: `0022500976`). 

The baseline log-odds (intercept) is **+0.25211**.

| Feature | Raw Value | Scaler Mean | Scaler Std | Scaled Value | Coefficient | Contribution |
|---------|-----------|-------------|------------|--------------|-------------|--------------|
| `delta_glicko` | 141.541 | -2.3256 | 163.349 | +0.8807 | +0.2670 | **+0.2351** |
| `delta_ewma_efg` | -0.0207 | -0.0004 | 0.0287 | -0.7084 | +0.1847 | **-0.1309** |
| `delta_ewma_tov` | -0.0212 | 0.0001 | 0.0145 | -1.4666 | -0.0757 | **+0.1110** |
| `delta_ewma_oreb`| -0.0392 | -0.0001 | 0.0358 | -1.0931 | +0.0489 | **-0.0534** |
| `delta_ewma_ftr` | -0.0446 | -0.0001 | 0.0359 | -1.2413 | +0.0245 | **-0.0304** |
| `home_glicko` | 1722.443| 1500.962| 113.805 | +1.9461 | +0.2437 | **+0.4743** |
| `away_glicko` | 1580.902| 1503.288| 113.537 | +0.6836 | -0.1399 | **-0.0956** |
| `home_rest_days` | 2.000 | 3.3355 | 19.777 | -0.0675 | +0.0231 | **-0.0016** |
| `away_rest_days` | 1.000 | 3.2729 | 20.153 | -0.1128 | -0.0431 | **+0.0049** |

**Running the final math:**
1. Summing all 9 contributions: `0.2351 - 0.1309 + 0.1110 - 0.0534 - 0.0304 + 0.4743 - 0.0956 - 0.0016 + 0.0049 = 0.5134`
2. Adding the Intercept: `0.5134 + 0.2521 = 0.7655` (Total Log-Odds)
3. Sigmoid Transformation: $1 / (1 + e^{-0.7655}) = 1 / (1 + 0.4651)$
4. Final Home Win Probability: **68.25%**

*(In this game, OKC is favored due to massive absolute and relative Glicko advantages, combined with an away team turnover problem, completely overcoming the fact that Minnesota has a higher eFG%).*

## 4. Sanity Framing

It is crucial to remember that this is a **linear** model. Its predictions are purely additive. There are **zero interaction effects** between features. For example, the model mechanically adds the exact same penalty for an away team's lack of rest whether they are playing the 1st seed or the 30th seed. It cannot reason that "rest matters more when teams are evenly matched." 

While this is a known simplification, our earlier extensive XGBoost tests proved that moving to non-linear tree ensembles (which natively handle interaction effects) yielded virtually identical Log Loss (0.614 vs 0.618) and no gain in accuracy. This strongly suggests that within this specific feature space, additive linear combinations capture almost the entirety of the actionable predictive signal.
