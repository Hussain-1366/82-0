from sqlalchemy import text
from src.database import SessionLocal
session = SessionLocal()
result = session.execute(text("""
    SELECT DISTINCT season, MIN(game_date), MAX(game_date), COUNT(*)
    FROM games
    WHERE game_date BETWEEN '2020-12-22' AND '2021-07-31'
    GROUP BY season
    ORDER BY season
"""))
rows = result.fetchall()
print('season          | min_game_date | max_game_date | count')
print('-' * 65)
for r in rows:
    print(f'{repr(r[0]):15} | {r[1]}      | {r[2]}      | {r[3]}')
session.close()
