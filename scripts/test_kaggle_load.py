import pandas as pd
from sqlalchemy import text
from src.database import SessionLocal
from src.models.game import Game
from src.models.box_score import TeamBoxScore
from datetime import datetime

def load_week():
    df = pd.read_csv('data/dataset/archive/csv/game.csv')
    df['game_date'] = pd.to_datetime(df['game_date'])
    
    # Filter for first week of 2018-19 season
    start_date = pd.to_datetime('2018-10-16')
    end_date = pd.to_datetime('2018-10-22')
    df_week = df[(df['game_date'] >= start_date) & (df['game_date'] <= end_date)].copy()
    
    print(f"Found {len(df_week)} games for test week {start_date.date()} to {end_date.date()}")
    
    session = SessionLocal()
    games_upserted = 0
    box_scores_upserted = 0
    
    sample_outputs = []
    
    try:
        for _, row in df_week.iterrows():
            game_id = str(row['game_id']).zfill(10)
            
            year = str(row['season_id'])[-4:]
            season = f"{year}-{str(int(year) + 1)[-2:]}"
            season_type = row['season_type'] if pd.notna(row['season_type']) else "Regular Season"
            
            game = Game(
                game_id=game_id,
                game_date=row['game_date'].date(),
                season=season,
                season_type=season_type,
                home_team_id=int(row['team_id_home']),
                away_team_id=int(row['team_id_away']),
                home_score=int(row['pts_home']) if pd.notna(row['pts_home']) else 0,
                away_score=int(row['pts_away']) if pd.notna(row['pts_away']) else 0,
                status="Final"
            )
            session.merge(game)
            games_upserted += 1
            
            # Home Box Score
            home_bs = TeamBoxScore(
                game_id=game_id,
                team_id=int(row['team_id_home']),
                pts=int(row['pts_home']) if pd.notna(row['pts_home']) else 0,
                oreb=int(row['oreb_home']) if pd.notna(row['oreb_home']) else 0,
                dreb=int(row['dreb_home']) if pd.notna(row['dreb_home']) else 0,
                ast=int(row['ast_home']) if pd.notna(row['ast_home']) else 0,
                stl=int(row['stl_home']) if pd.notna(row['stl_home']) else 0,
                blk=int(row['blk_home']) if pd.notna(row['blk_home']) else 0,
                tov=int(row['tov_home']) if pd.notna(row['tov_home']) else 0,
                pf=int(row['pf_home']) if pd.notna(row['pf_home']) else 0,
                fgm=int(row['fgm_home']) if pd.notna(row['fgm_home']) else 0,
                fga=int(row['fga_home']) if pd.notna(row['fga_home']) else 0,
                fg3m=int(row['fg3m_home']) if pd.notna(row['fg3m_home']) else 0,
                fg3a=int(row['fg3a_home']) if pd.notna(row['fg3a_home']) else 0,
                ftm=int(row['ftm_home']) if pd.notna(row['ftm_home']) else 0,
                fta=int(row['fta_home']) if pd.notna(row['fta_home']) else 0
            )
            session.merge(home_bs)
            box_scores_upserted += 1
            
            # Away Box Score
            away_bs = TeamBoxScore(
                game_id=game_id,
                team_id=int(row['team_id_away']),
                pts=int(row['pts_away']) if pd.notna(row['pts_away']) else 0,
                oreb=int(row['oreb_away']) if pd.notna(row['oreb_away']) else 0,
                dreb=int(row['dreb_away']) if pd.notna(row['dreb_away']) else 0,
                ast=int(row['ast_away']) if pd.notna(row['ast_away']) else 0,
                stl=int(row['stl_away']) if pd.notna(row['stl_away']) else 0,
                blk=int(row['blk_away']) if pd.notna(row['blk_away']) else 0,
                tov=int(row['tov_away']) if pd.notna(row['tov_away']) else 0,
                pf=int(row['pf_away']) if pd.notna(row['pf_away']) else 0,
                fgm=int(row['fgm_away']) if pd.notna(row['fgm_away']) else 0,
                fga=int(row['fga_away']) if pd.notna(row['fga_away']) else 0,
                fg3m=int(row['fg3m_away']) if pd.notna(row['fg3m_away']) else 0,
                fg3a=int(row['fg3a_away']) if pd.notna(row['fg3a_away']) else 0,
                ftm=int(row['ftm_away']) if pd.notna(row['ftm_away']) else 0,
                fta=int(row['fta_away']) if pd.notna(row['fta_away']) else 0
            )
            session.merge(away_bs)
            box_scores_upserted += 1
            
            if len(sample_outputs) < 5:
                sample_outputs.append({
                    'game_id': game_id,
                    'date': str(row['game_date'].date()),
                    'home_team_id': home_bs.team_id,
                    'home_pts': home_bs.pts,
                    'away_team_id': away_bs.team_id,
                    'away_pts': away_bs.pts,
                    'matchup': row['matchup_home']
                })
                
        session.commit()
        print(f"Successfully committed {games_upserted} games and {box_scores_upserted} box scores.")
        print("\n--- 5-Game Sample ---")
        for s in sample_outputs:
            print(s)
            
    except Exception as e:
        session.rollback()
        print(f"Error: {e}")
    finally:
        session.close()

if __name__ == "__main__":
    load_week()
