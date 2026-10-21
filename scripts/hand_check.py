"""
scripts/hand_check.py

Independent verification of one row in team_game_features.

Deliberately does NOT import src.features.four_factors or src.ratings.glicko2.
The whole point is to catch a bug that both the implementation and its own
unit tests might share -- so the EWMA math here is reimplemented from the
raw mathematical definition, in plain Python, not by calling pandas .ewm()
or the project's own functions.

For Glicko, we don't re-derive the algorithm (that's already covered by the
Glickman golden-value unit test) -- instead we check the thing unit tests
CAN'T catch: whether the point-in-time lookup actually grabbed the rating
snapshot from strictly before the target game, not after or including it.

Usage:
    set DATABASE_URL first (same one your app uses), then:
    python -m scripts.hand_check --team LAL --game-id 0022300500
"""

from __future__ import annotations

import argparse
import math
import os

import psycopg
from psycopg.rows import dict_row


def get_conn():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("Set DATABASE_URL before running this script.")
    # normalize sqlalchemy-style URL to a plain psycopg DSN if needed
    url = url.replace("postgresql+psycopg://", "postgresql://")
    return psycopg.connect(url, row_factory=dict_row)


def manual_ewma(values: list[float], halflife: int) -> float | None:
    """Pure-Python reimplementation of pandas' adjusted EWMA, from the
    documented formula -- not calling pandas at all.

    y_t = sum_i (1-alpha)^i * x_{t-i}  /  sum_i (1-alpha)^i
    alpha = 1 - 0.5 ** (1/halflife)
    """
    if len(values) < 3:  # matches min_periods=3 in the real pipeline
        return None
    alpha = 1 - 0.5 ** (1 / halflife)
    n = len(values)
    weighted_sum = 0.0
    weight_total = 0.0
    # values[-1] is the most recent game -> weight (1-alpha)^0
    for i, x in enumerate(reversed(values)):
        w = (1 - alpha) ** i
        weighted_sum += w * x
        weight_total += w
    return weighted_sum / weight_total


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--team", required=True, help="team abbreviation, e.g. LAL")
    parser.add_argument("--game-id", required=True, help="target game_id to check")
    parser.add_argument("--halflife", type=int, default=int(os.environ.get("EWMA_HALF_LIFE", 10)))
    args = parser.parse_args()

    with get_conn() as conn:
        cur = conn.cursor()

        # 1. Resolve team_id and the target game's date
        cur.execute("SELECT team_id FROM teams WHERE abbreviation = %s", (args.team,))
        row = cur.fetchone()
        if not row:
            raise SystemExit(f"Team {args.team} not found.")
        team_id = row["team_id"]

        cur.execute("SELECT game_date FROM games WHERE game_id = %s", (args.game_id,))
        row = cur.fetchone()
        if not row:
            raise SystemExit(f"Game {args.game_id} not found.")
        target_date = row["game_date"]

        print(f"Team: {args.team} (team_id={team_id})")
        print(f"Target game: {args.game_id} on {target_date}\n")

        # 2. Pull raw box scores strictly before target_date, with opponent DREB
        #    (self-join, same as the real pipeline's Option A -- but written
        #    independently here, not imported)
        cur.execute(
            """
            SELECT g.game_date, tb.fgm, tb.fga, tb.fg3m, tb.ftm, tb.fta,
                   tb.oreb, tb.tov, opp.dreb AS opp_dreb
            FROM team_box_scores tb
            JOIN games g ON g.game_id = tb.game_id
            JOIN team_box_scores opp
                 ON opp.game_id = tb.game_id AND opp.team_id != tb.team_id
            WHERE tb.team_id = %s AND g.game_date < %s AND g.status = 'final'
            ORDER BY g.game_date ASC
            """,
            (team_id, target_date),
        )
        rows = cur.fetchall()
        print(f"Found {len(rows)} prior completed games strictly before {target_date}.\n")

        # 3. Manually derive four factors per game
        efg, tov_pct, oreb_pct, ftr = [], [], [], []
        print(f"{'date':<12}{'eFG%':>8}{'TOV%':>8}{'ORB%':>8}{'FTr':>8}")
        for r in rows:
            e = (r["fgm"] + 0.5 * r["fg3m"]) / r["fga"]
            t = r["tov"] / (r["fga"] + 0.44 * r["fta"] + r["tov"])
            o = r["oreb"] / (r["oreb"] + r["opp_dreb"])
            f = r["fta"] / r["fga"]
            efg.append(e); tov_pct.append(t); oreb_pct.append(o); ftr.append(f)
            print(f"{str(r['game_date']):<12}{e:>8.4f}{t:>8.4f}{o:>8.4f}{f:>8.4f}")

        manual_efg = manual_ewma(efg, args.halflife)
        manual_tov = manual_ewma(tov_pct, args.halflife)
        manual_oreb = manual_ewma(oreb_pct, args.halflife)
        manual_ftr = manual_ewma(ftr, args.halflife)

        print("\nManually computed EWMA (independent implementation):")
        print(f"  ewma_efg_pct  = {manual_efg}")
        print(f"  ewma_tov_pct  = {manual_tov}")
        print(f"  ewma_oreb_pct = {manual_oreb}")
        print(f"  ewma_ftr      = {manual_ftr}")

        # 4. Pull the stored row from team_game_features
        cur.execute(
            """
            SELECT ewma_efg_pct, ewma_tov_pct, ewma_oreb_pct, ewma_ftr,
                   glicko_rating, glicko_rd
            FROM team_game_features
            WHERE game_id = %s AND team_id = %s
            """,
            (args.game_id, team_id),
        )
        stored = cur.fetchone()
        if not stored:
            raise SystemExit("No stored feature row found for this team/game -- run the pipeline first.")

        print("\nStored in team_game_features:")
        for k, v in stored.items():
            print(f"  {k} = {v}")

        print("\n--- Diffs (manual vs stored) ---")
        for label, manual_val, key in [
            ("efg_pct", manual_efg, "ewma_efg_pct"),
            ("tov_pct", manual_tov, "ewma_tov_pct"),
            ("oreb_pct", manual_oreb, "ewma_oreb_pct"),
            ("ftr", manual_ftr, "ewma_ftr"),
        ]:
            stored_val = stored[key]
            if manual_val is None or stored_val is None:
                print(f"  {label}: manual={manual_val} stored={stored_val} (one is None)")
                continue
            diff = abs(float(manual_val) - float(stored_val))
            flag = "  <-- MISMATCH" if diff > 0.001 else ""
            print(f"  {label}: manual={manual_val:.6f} stored={float(stored_val):.6f} diff={diff:.6f}{flag}")

        # 5. Point-in-time check for Glicko -- was the stored rating actually
        #    the snapshot from strictly BEFORE this game, not after/including it?
        cur.execute(
            """
            SELECT game_date, rating, rd
            FROM rating_history
            WHERE team_id = %s AND game_date < %s
            ORDER BY game_date DESC
            LIMIT 1
            """,
            (team_id, target_date),
        )
        latest_prior = cur.fetchone()

        cur.execute(
            """
            SELECT game_date, rating, rd
            FROM rating_history
            WHERE team_id = %s AND game_date >= %s
            ORDER BY game_date ASC
            LIMIT 1
            """,
            (team_id, target_date),
        )
        first_on_or_after = cur.fetchone()

        print("\n--- Glicko point-in-time check ---")
        print(f"  Latest rating_history row BEFORE {target_date}: {latest_prior}")
        print(f"  First rating_history row ON/AFTER {target_date}: {first_on_or_after}")
        print(f"  Stored glicko_rating in feature row: {stored['glicko_rating']}")
        if latest_prior:
            matches = abs(float(latest_prior["rating"]) - float(stored["glicko_rating"])) < 0.001
            print(f"  Matches the pre-game snapshot? {'YES' if matches else 'NO -- MISMATCH'}")
        else:
            print("  No prior rating_history row exists (this may be team's first tracked game).")


if __name__ == "__main__":
    main()
