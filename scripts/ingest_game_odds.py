import pandas as pd
from sqlalchemy import text
from collections import defaultdict
from src.database import SessionLocal
import datetime

MAPPING = {
    "gs": "GSW",
    "no": "NOP",
    "ny": "NYK",
    "sa": "SAS",
    "utah": "UTA",
    "wsh": "WAS"
}

def main():
    print("Loading CSV...")
    df = pd.read_csv("data/nba_2008-2026.csv")
    
    # Pre-process odds DF
    df['home_mapped'] = df['home'].apply(lambda x: MAPPING.get(x, x.upper()))
    df['away_mapped'] = df['away'].apply(lambda x: MAPPING.get(x, x.upper()))
    df['game_date'] = pd.to_datetime(df['date']).dt.date
    
    # Calculate standard spread_close (positive = home favored)
    def calc_spread(row):
        s = float(row['spread'])
        if row['whos_favored'] == 'home':
            return s
        elif row['whos_favored'] == 'away':
            return -s
        else:
            return 0.0 # Pick'em
    
    df['spread_close'] = df.apply(calc_spread, axis=1)
    
    # Determine source (rough heuristic based on date as per dataset description)
    df['odds_source'] = df['game_date'].apply(
        lambda d: 'espn' if d >= datetime.date(2023, 1, 17) else 'sbr'
    )
    
    with SessionLocal() as session:
        # Create Table if not exists
        session.execute(text("""
            CREATE TABLE IF NOT EXISTS game_odds (
                game_id       VARCHAR(10) PRIMARY KEY REFERENCES games(game_id),
                spread_close  FLOAT NOT NULL,
                total_close   FLOAT,
                ml_home_close INTEGER,
                ml_away_close INTEGER,
                odds_source   VARCHAR(50) NOT NULL
            )
        """))
        session.execute(text("DELETE FROM game_odds")) # Re-ingest safely
        session.commit()
        
        # Pull all DB games for our target test seasons (2021-22 to 2025-26) to check match rate
        target_seasons = ['2021-22', '2022-23', '2023-24', '2024-25', '2025-26']
        seasons_str = ",".join(f"'{s}'" for s in target_seasons)
        
        # Load db games with team abbreviations
        db_games = session.execute(text(f"""
            SELECT g.game_id, g.game_date, g.season, t_home.abbreviation as home_team, t_away.abbreviation as away_team 
            FROM games g
            JOIN teams t_home ON g.home_team_id = t_home.team_id
            JOIN teams t_away ON g.away_team_id = t_away.team_id
            WHERE g.season IN ({seasons_str}) AND g.status = 'final'
        """)).fetchall()
        
        # Check duplicates in Odds data for the date, home, away grouping
        odds_dupes = df.groupby(['game_date', 'home_mapped', 'away_mapped']).size().reset_index(name='counts')
        odds_dupes = odds_dupes[odds_dupes['counts'] > 1]
        
        if len(odds_dupes) > 0:
            print("WARNING: Duplicates found in odds CSV!")
            print(odds_dupes)
            return
            
        # Join strategy using dictionaries
        odds_dict = {}
        for _, row in df.iterrows():
            key = (row['game_date'], row['home_mapped'], row['away_mapped'])
            odds_dict[key] = row
            
        # Match DB games
        matched_rows = []
        db_dupes = set()
        seen_keys = set()
        
        season_stats = {s: {'total': 0, 'matched': 0} for s in target_seasons}
        
        for g in db_games:
            season_stats[g.season]['total'] += 1
            key = (g.game_date, g.home_team, g.away_team)
            
            if key in seen_keys:
                db_dupes.add(key)
                continue
            seen_keys.add(key)
            
            if key in odds_dict:
                row = odds_dict[key]
                season_stats[g.season]['matched'] += 1
                matched_rows.append({
                    "game_id": g.game_id,
                    "spread_close": row['spread_close'],
                    "total_close": float(row['total']) if pd.notnull(row['total']) else None,
                    "ml_home_close": int(row['moneyline_home']) if pd.notnull(row['moneyline_home']) else None,
                    "ml_away_close": int(row['moneyline_away']) if pd.notnull(row['moneyline_away']) else None,
                    "odds_source": row['odds_source']
                })
        
        if len(db_dupes) > 0:
            print("WARNING: Duplicates found in DB games for the same date/teams!")
            print(db_dupes)
            return
            
        print("\n--- Match Rates per Season ---")
        for s in target_seasons:
            tot = season_stats[s]['total']
            mat = season_stats[s]['matched']
            rate = (mat / tot * 100) if tot > 0 else 0
            print(f"Season {s}: {mat}/{tot} games matched ({rate:.2f}%)")
            
        print("\nInserting matched rows into game_odds...")
        if matched_rows:
            session.execute(text("""
                INSERT INTO game_odds (game_id, spread_close, total_close, ml_home_close, ml_away_close, odds_source)
                VALUES (:game_id, :spread_close, :total_close, :ml_home_close, :ml_away_close, :odds_source)
            """), matched_rows)
            session.commit()
            print(f"Successfully inserted {len(matched_rows)} rows.")

if __name__ == "__main__":
    main()
