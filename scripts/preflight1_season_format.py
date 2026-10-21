"""Pre-flight 1: Season string format consistency check across both segments."""
from sqlalchemy import text
from src.database import SessionLocal

session = SessionLocal()

print("=== Kaggle segment (game_date < 2020-12-22) ===")
result = session.execute(text(
    "SELECT DISTINCT season FROM games WHERE game_date < '2020-12-22' ORDER BY season"
))
kaggle_seasons = [row[0] for row in result.fetchall()]
for s in kaggle_seasons:
    print(f"  {repr(s)}")

print()
print("=== nba_api segment (game_date >= 2020-12-22) ===")
result = session.execute(text(
    "SELECT DISTINCT season FROM games WHERE game_date >= '2020-12-22' ORDER BY season"
))
api_seasons = [row[0] for row in result.fetchall()]
for s in api_seasons:
    print(f"  {repr(s)}")

print()
print(f"Kaggle season count: {len(kaggle_seasons)}")
print(f"nba_api season count: {len(api_seasons)}")
print(f"Formats match: {set(type(s) for s in kaggle_seasons) == set(type(s) for s in api_seasons)}")

# Check if format looks like YYYY-YY vs raw integers
kaggle_looks_numeric = all(s.isdigit() for s in kaggle_seasons if s)
api_looks_numeric = all(s.isdigit() for s in api_seasons if s)
print(f"Kaggle all-numeric: {kaggle_looks_numeric}")
print(f"nba_api all-numeric: {api_looks_numeric}")

session.close()
