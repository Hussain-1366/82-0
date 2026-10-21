from src.database import SessionLocal
from sqlalchemy import text
s = SessionLocal()
print('Total 2025-26 games:', s.execute(text("SELECT COUNT(*) FROM games WHERE season = '2025-26'")).scalar())
print('IST games:', s.execute(text("SELECT COUNT(*) FROM games WHERE season = '2025-26' AND is_tournament = true")).scalar())
dupes = s.execute(text("SELECT game_id, COUNT(*) FROM games WHERE season = '2025-26' GROUP BY game_id HAVING COUNT(*) > 1")).fetchall()
print('Duplicates:', dupes)
