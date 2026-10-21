"""
Pick one representative game per season for spot-checking historical features.
Selects a mid-season game for each target year to avoid edge cases.
"""
from src.database import SessionLocal
from sqlalchemy import text

s = SessionLocal()

for season, approx_date in [
    ("2018-19", "2019-02-15"),  # mid-season 2019
    ("2020-21", "2021-02-15"),  # mid-season 2021
    ("2022-23", "2023-02-15"),  # mid-season 2023
]:
    row = s.execute(text("""
        SELECT g.game_id, g.game_date, t_home.abbreviation AS home, t_away.abbreviation AS away
        FROM games g
        JOIN teams t_home ON t_home.team_id = g.home_team_id
        JOIN teams t_away ON t_away.team_id = g.away_team_id
        WHERE g.season = :season
          AND g.game_date >= :approx_date
          AND g.status = 'final'
        ORDER BY g.game_date ASC
        LIMIT 1
    """), {"season": season, "approx_date": approx_date}).fetchone()
    if row:
        print(f"{season}: game_id={row.game_id}  date={row.game_date}  {row.home} vs {row.away}")
    else:
        print(f"{season}: NO GAME FOUND")

s.close()
