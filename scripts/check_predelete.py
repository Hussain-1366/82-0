from sqlalchemy import text
from src.database import SessionLocal

session = SessionLocal()

rh_count = session.execute(text("SELECT COUNT(*) FROM rating_history WHERE game_date >= '2025-10-22'")).scalar()
tgf_count = session.execute(text("SELECT COUNT(*) FROM team_game_features WHERE game_id IN (SELECT game_id FROM games WHERE season = '2025-26')")).scalar()

print(f"rating_history count: {rh_count}")
print(f"team_game_features count: {tgf_count}")

oct21 = session.execute(text("SELECT g.game_id, home_score, away_score FROM games g JOIN team_box_scores tb ON tb.game_id = g.game_id WHERE g.game_date = '2025-10-21'")).fetchall()
print(f"Oct 21 scores: {oct21}")

session.close()
