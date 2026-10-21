from sqlalchemy import text
from src.database import SessionLocal

session = SessionLocal()

rh_count = session.execute(text("SELECT COUNT(*) FROM rating_history WHERE game_date >= '2025-10-21'")).scalar()
tgf_count = session.execute(text("SELECT COUNT(*) FROM team_game_features WHERE game_id IN (SELECT game_id FROM games WHERE season = '2025-26')")).scalar()

print(f"SELECT COUNT(*) FROM rating_history WHERE game_date >= '2025-10-21';\n> {rh_count}")
print(f"SELECT COUNT(*) FROM team_game_features WHERE game_id IN (SELECT game_id FROM games WHERE season = '2025-26');\n> {tgf_count}")

session.close()
