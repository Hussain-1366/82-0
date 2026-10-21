from nba_api.stats.endpoints import leaguegamefinder
from src.database import SessionLocal
from sqlalchemy import text

res = leaguegamefinder.LeagueGameFinder(team_id_nullable=1610612741, season_nullable='2025-26', season_type_nullable='Regular Season').get_data_frames()[0]
api_games = set(res['GAME_ID'].tolist())

session = SessionLocal()
db_games = set([r[0] for r in session.execute(text("""
    SELECT game_id FROM games 
    WHERE season='2025-26' AND (home_team_id=1610612741 OR away_team_id=1610612741)
""")).fetchall()])

missing = list(api_games - db_games)
print('Missing game_ids:', missing)

for game_id in missing:
    game_info = res[res['GAME_ID'] == game_id]
    print(game_info[['GAME_ID', 'GAME_DATE', 'MATCHUP', 'WL']])
