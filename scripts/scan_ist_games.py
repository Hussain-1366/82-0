"""
Scan ApiCache for ALL game_ids with digit[2]=='6' (In-Season Tournament games)
across 2023-24 through 2025-26 seasons. Cross-check against games table.
Report any missing entries and backfill them.
"""
import json
import datetime
import time
from sqlalchemy import text
from src.database import SessionLocal
from src.ingestion.game_fetcher import fetch_games_for_date, upsert_game, fetch_box_score_for_game, upsert_box_score
from src.models.api_cache import ApiCache

session = SessionLocal()

# ── Step 1: scan API cache for all '006' game_ids ──────────────────────────
print("Scanning ApiCache for all '006' game_ids...")
# Dates in scope: 2023-10-01 through today
start = datetime.date(2023, 10, 1)
end = datetime.date(2026, 7, 22)

# Query all scoreboard cache keys in range
cache_rows = session.query(ApiCache).filter(
    ApiCache.cache_key >= f"games:{start.isoformat()}",
    ApiCache.cache_key <= f"games:{end.isoformat()}",
).all()
print(f"Total cached scoreboard days to scan: {len(cache_rows)}")

ist_game_ids_in_cache = {}  # game_id -> date
for row in cache_rows:
    date_str = row.cache_key.replace("games:", "")
    try:
        payload = row.payload
        games = payload.get("GameHeader", [])
        for g in games:
            gid = g.get("GAME_ID", "")
            if len(gid) >= 3 and gid[2] == '6':
                ist_game_ids_in_cache[gid] = date_str
    except Exception as e:
        print(f"  Error parsing cache for {row.cache_key}: {e}")

print(f"\nAll '006' game_ids found in cache:")
for gid, date in sorted(ist_game_ids_in_cache.items()):
    print(f"  game_id={gid}  date={date}")

# ── Step 2: cross-check against games table ────────────────────────────────
print(f"\nCross-checking against games table (is_tournament=True)...")
db_tournament_ids = set(
    row[0] for row in session.execute(
        text("SELECT game_id FROM games WHERE game_id LIKE '006%'")
    ).fetchall()
)
print(f"game_ids in DB with is_tournament prefix ('006'): {sorted(db_tournament_ids)}")

missing = {gid: date for gid, date in ist_game_ids_in_cache.items() if gid not in db_tournament_ids}
print(f"\nMissing from DB: {missing}")

# ── Step 3: backfill missing IST games ────────────────────────────────────
if missing:
    print("\nBackfilling missing IST games...")
    for gid, date_str in missing.items():
        target_date = datetime.date.fromisoformat(date_str)
        games_data = fetch_games_for_date(session, target_date)
        for g in games_data:
            if g['GAME_ID'] == gid:
                if g.get('HOME_TEAM_ID') is None:
                    print(f"  SKIP {gid}: HOME_TEAM_ID is None (game not yet played or future)")
                    continue
                upsert_game(session, g)
                bs_data = fetch_box_score_for_game(session, gid)
                if len(bs_data) == 2:
                    for bs in bs_data:
                        upsert_box_score(session, gid, bs["TEAM_ID"], bs)
                    print(f"  Backfilled {gid}")
                else:
                    print(f"  SKIP {gid}: box score had {len(bs_data)} teams (not yet played?)")
        session.commit()
        time.sleep(0.5)
else:
    print("No missing IST games - DB is complete.")

# -- Step 4: final verification ---------------------------------------------
print("\n-- Final verification --")
db_tournament_ids_after = set(
    row[0] for row in session.execute(
        text("SELECT game_id FROM games WHERE game_id LIKE '006%'")
    ).fetchall()
)
print(f"game_ids in DB after backfill: {sorted(db_tournament_ids_after)}")
remaining_missing = {gid for gid in ist_game_ids_in_cache if gid not in db_tournament_ids_after}
if remaining_missing:
    print(f"STILL MISSING (unplayable/future): {remaining_missing}")
else:
    print("All IST game_ids from cache that are playable are present in DB. Zero gaps.")

session.close()
