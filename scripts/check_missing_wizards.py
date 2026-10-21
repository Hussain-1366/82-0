from nba_api.stats.endpoints import leaguegamefinder
from src.database import SessionLocal
from sqlalchemy import text

res = leaguegamefinder.LeagueGameFinder(team_id_nullable=1610612764, season_nullable='2025-26', season_type_nullable='Regular Season').get_data_frames()[0]
api_games = set(res['GAME_ID'].tolist())

session = SessionLocal()
db_games = set([r[0] for r in session.execute(text("""
    SELECT game_id FROM games 
    WHERE season='2025-26' AND (home_team_id=1610612764 OR away_team_id=1610612764)
""")).fetchall()])

missing = list(api_games - db_games)
print('Missing game_ids for Wizards:', missing)
if missing:
    print(res[res['GAME_ID'].isin(missing)][['GAME_ID', 'GAME_DATE', 'MATCHUP', 'WL']])

res_okc = leaguegamefinder.LeagueGameFinder(team_id_nullable=1610612760, season_nullable='2025-26', season_type_nullable='Regular Season').get_data_frames()[0]
api_games_okc = set(res_okc['GAME_ID'].tolist())
db_games_okc = set([r[0] for r in session.execute(text("""
    SELECT game_id FROM games 
    WHERE season='2025-26' AND (home_team_id=1610612760 OR away_team_id=1610612760)
""")).fetchall()])
missing_okc = list(api_games_okc - db_games_okc)
print('Missing game_ids for Thunder:', missing_okc)
if missing_okc:
    print(res_okc[res_okc['GAME_ID'].isin(missing_okc)][['GAME_ID', 'GAME_DATE', 'MATCHUP', 'WL']])
session.close()
