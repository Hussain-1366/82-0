from sqlalchemy import text
from src.database import SessionLocal
session = SessionLocal()
games = session.execute(text("SELECT game_id, status, home_score, away_score FROM games WHERE game_date='2025-11-01'")).fetchall()
for g in games[:5]:
    print(g)
session.close()
