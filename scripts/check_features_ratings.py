from sqlalchemy import text
from src.database import SessionLocal
session = SessionLocal()
f = session.execute(text("SELECT count(*) FROM team_game_features WHERE game_id IN (SELECT game_id FROM games WHERE season='2025-26')")).scalar()
r = session.execute(text("SELECT count(*) FROM rating_history WHERE game_date >= '2025-10-22'")).scalar()
print('features:', f)
print('ratings:', r)
session.close()
