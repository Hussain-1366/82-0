from sqlalchemy import text
from src.database import SessionLocal
session = SessionLocal()
bulls = session.execute(text("""
    SELECT count(*) FROM games 
    WHERE season='2025-26' AND (home_team_id=1610612741 OR away_team_id=1610612741)
""")).scalar()
cavs = session.execute(text("""
    SELECT count(*) FROM games 
    WHERE season='2025-26' AND (home_team_id=1610612739 OR away_team_id=1610612739)
""")).scalar()
print('DB Bulls games in 2025-26:', bulls)
print('DB Cavs games in 2025-26:', cavs)
session.close()
