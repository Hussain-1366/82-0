from sqlalchemy import text
from src.database import SessionLocal

session = SessionLocal()
games_count = session.execute(text("SELECT COUNT(*) FROM games WHERE season = '2025-26'")).scalar()
box_scores_count = session.execute(text('''
    SELECT COUNT(t.*) FROM team_box_scores t 
    JOIN games g ON g.game_id = t.game_id 
    WHERE g.season = '2025-26'
''')).scalar()
orphans = session.execute(text('''
    SELECT COUNT(*) FROM team_box_scores t 
    LEFT JOIN games g ON g.game_id = t.game_id 
    WHERE g.game_id IS NULL
''')).scalar()

print(f'2025-26 Games: {games_count}')
print(f'2025-26 Team Box Scores: {box_scores_count} (Expected: {games_count * 2})')
print(f'Orphaned Box Scores (overall): {orphans}')

session.close()
