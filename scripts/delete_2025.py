from sqlalchemy import text
from src.database import SessionLocal

session = SessionLocal()

session.execute(text("DELETE FROM rating_history WHERE game_date >= '2025-10-21'"))
session.execute(text("DELETE FROM team_game_features WHERE game_id IN (SELECT game_id FROM games WHERE season = '2025-26')"))
session.execute(text("DELETE FROM team_box_scores WHERE game_id IN (SELECT game_id FROM games WHERE season = '2025-26')"))
session.execute(text("DELETE FROM games WHERE season = '2025-26'"))

session.commit()
session.close()
print("Deletions complete.")
