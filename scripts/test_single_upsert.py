from datetime import date
from src.database import SessionLocal
from src.ingestion.game_fetcher import fetch_games_for_date, upsert_game
from src.models.game import Game

def run_test():
    session = SessionLocal()
    # 1. Fetch
    games_data = fetch_games_for_date(session, date(2025, 10, 21))
    
    # 2. Pick one game
    target_game_data = games_data[0]
    target_game_id = target_game_data["GAME_ID"]
    
    # 3. Upsert
    upsert_game(session, target_game_data)
    session.commit()
    
    # 4. Query back
    game = session.query(Game).filter_by(game_id=target_game_id).first()
    print("--- Single Row DB Check ---")
    print(f"game_id: {game.game_id}")
    print(f"home_score: {game.home_score}")
    print(f"away_score: {game.away_score}")
    print(f"season: {game.season}")
    print(f"season_type: {game.season_type}")
    print(f"is_tournament: {game.is_tournament}")

if __name__ == "__main__":
    run_test()
