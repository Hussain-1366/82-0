from sqlalchemy import text
from src.database import SessionLocal

session = SessionLocal()
query = text("""
    SELECT team_id, count(*) as c 
    FROM (
        SELECT home_team_id as team_id FROM games WHERE season='2025-26'
        UNION ALL
        SELECT away_team_id as team_id FROM games WHERE season='2025-26'
    ) as t
    GROUP BY team_id
    HAVING count(*) < 82
""")
result = session.execute(query)
rows = result.fetchall()
print('Teams with less than 82 games in 2025-26:')
for r in rows:
    print(f'Team: {r.team_id}, Games: {r.c}')
if not rows:
    print('None found.')
session.close()
