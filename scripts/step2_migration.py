from sqlalchemy import text
from src.database import SessionLocal
from src.models.game import Game
import datetime

def migrate_and_backfill():
    session = SessionLocal()
    
    # Run migration if not already run
    try:
        session.execute(text("ALTER TABLE games ADD COLUMN is_tournament BOOLEAN DEFAULT FALSE;"))
        session.commit()
        print("Migration applied successfully.")
    except Exception as e:
        print(f"Migration error (already applied?): {e}")
        session.rollback()

    from src.ingestion.game_fetcher import fetch_games_for_date, upsert_game, fetch_box_score_for_game, upsert_box_score
    
    dates_to_fetch = [datetime.date(2023, 12, 9), datetime.date(2024, 12, 17)]
    added_count = 0
    
    for date_to_fetch in dates_to_fetch:
        games_data = fetch_games_for_date(session, date_to_fetch)
        print(f"Fetched {len(games_data)} games from API for {date_to_fetch}")
        
        for g in games_data:
            gid = g['GAME_ID']
            if gid.startswith('006'):
                # 0062400001
                print(f"Upserting tournament game {gid}...")
                upsert_game(session, g)
                bs_data = fetch_box_score_for_game(session, gid)
                if len(bs_data) == 2:
                    for bs in bs_data:
                        upsert_box_score(session, gid, bs["TEAM_ID"], bs)
                    added_count += 1
                    print(f"Successfully backfilled {gid}")
                else:
                    print(f"Failed to fetch boxscore for {gid}")
                
    session.close()
    return added_count

if __name__ == "__main__":
    added = migrate_and_backfill()
    print(f"Total tournament games added: {added}")
