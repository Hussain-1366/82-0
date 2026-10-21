from sqlalchemy import text
from src.database import SessionLocal

session = SessionLocal()

print('Query 1:')
res1 = session.execute(text("SELECT COUNT(*) FROM games WHERE season = '2025-26'")).scalar()
print(res1)

print('Query 2:')
res2 = session.execute(text("SELECT COUNT(*) FROM games WHERE season = '2025-26' AND is_tournament = true")).scalar()
print(res2)

print('Query 3:')
res3 = session.execute(text("SELECT game_id, COUNT(*) FROM games WHERE season = '2025-26' GROUP BY game_id HAVING COUNT(*) > 1")).fetchall()
print(res3)

session.close()
