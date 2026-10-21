from sqlalchemy import text
from src.database import SessionLocal

session = SessionLocal()

updates = {
    '2020': '2020-21',
    '2021': '2021-22',
    '2022': '2022-23',
    '2023': '2023-24',
    '2024': '2024-25',
    '2025': '2025-26'
}

total_affected = 0
print("--- 1. UPDATE Statements ---")
for old_s, new_s in updates.items():
    stmt = text("UPDATE games SET season = :new_s WHERE season = :old_s")
    res = session.execute(stmt, {'new_s': new_s, 'old_s': old_s})
    count = res.rowcount
    total_affected += count
    print(f"UPDATE games SET season = '{new_s}' WHERE season = '{old_s}'; -> {count} rows")

print(f"Total rows affected: {total_affected}")
session.commit()

print("\n--- 2. Pre-flight 1 Re-run (Distinct Seasons) ---")
print("=== Kaggle segment (game_date < 2020-12-22) ===")
res_kaggle = session.execute(text("SELECT DISTINCT season FROM games WHERE game_date < '2020-12-22' ORDER BY season"))
for r in res_kaggle.fetchall():
    print(f"  {repr(r[0])}")

print("=== nba_api segment (game_date >= 2020-12-22) ===")
res_api = session.execute(text("SELECT DISTINCT season FROM games WHERE game_date >= '2020-12-22' ORDER BY season"))
for r in res_api.fetchall():
    print(f"  {repr(r[0])}")

print("=== ALL seasons ===")
res_all = session.execute(text("SELECT DISTINCT season FROM games ORDER BY season"))
all_seasons = [r[0] for r in res_all.fetchall()]
for s in all_seasons:
    print(f"  {repr(s)}")

print("\n--- 3. FK Consistency Check ---")
total_games = session.execute(text("SELECT count(*) FROM games")).scalar()
total_box_scores = session.execute(text("SELECT count(*) FROM team_box_scores")).scalar()
print(f"Total rows in games: {total_games}")
print(f"Total rows in team_box_scores: {total_box_scores}")
is_exact_2x = (total_box_scores == 2 * total_games)
print(f"team_box_scores count == 2 * games count exactly: {is_exact_2x}")

orphans = session.execute(text("""
    SELECT count(*) 
    FROM team_box_scores bs 
    LEFT JOIN games g ON bs.game_id = g.game_id 
    WHERE g.game_id IS NULL
""")).scalar()
print(f"Orphaned box scores: {orphans}")

session.close()

# For Pre-flight 2
print("\n--- Pre-flight 2: Fold Structure Check ---")
expected_seasons = ['2018-19', '2019-20', '2020-21', '2021-22', '2022-23', '2023-24', '2024-25', '2025-26']
print(f"Expected seasons: {expected_seasons}")
print(f"Actual seasons:   {all_seasons}")
print(f"Match exactly?:   {all_seasons == expected_seasons}")
