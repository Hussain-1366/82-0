from sqlalchemy import text
from src.database import SessionLocal

session = SessionLocal()
games = session.execute(text("SELECT count(*) FROM games")).scalar()
box = session.execute(text("SELECT count(*) FROM team_box_scores")).scalar()
s2526 = session.execute(text("SELECT count(*) FROM games WHERE season='2025-26'")).scalar()
orphans = session.execute(text("""
    SELECT count(*) 
    FROM team_box_scores bs 
    LEFT JOIN games g ON bs.game_id = g.game_id 
    WHERE g.game_id IS NULL
""")).scalar()

print('games:', games)
print('team_box_scores:', box)
print('season 25-26 count:', s2526)
print('orphans:', orphans)
