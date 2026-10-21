import structlog
import pandas as pd
from src.database import SessionLocal
from src.models.team import Team
from src.models.game import Game
from src.models.rating_history import RatingHistory
from src.models.team_game_feature import TeamGameFeature
from src.features.builder import _pull_all_box_scores, _get_previous_game_date, _get_rating_as_of
from src.features.four_factors import compute_ewma_series
from src.features.situational import compute_rest_days
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy import text
from src.ratings.engine import reset_cache, process_completed_games
from src.labels.label_writer import backfill_labels_for_game

logger = structlog.get_logger()

def run():
    session = SessionLocal()
    
    # 1. DELETE existing features and ratings
    session.execute(text("DELETE FROM team_game_features"))
    session.execute(text("DELETE FROM rating_history"))
    session.commit()
    logger.info("Cleared old features and ratings")

    # 2. Backfill ratings
    reset_cache()
    games_rated = process_completed_games(session)
    logger.info("backfill_ratings_complete", games=games_rated)

    # 3. Compute EWMA for all teams in memory
    all_teams = [t.team_id for t in session.query(Team).all()]
    ewma_by_team_game = {}
    
    logger.info("Computing EWMA for all teams...")
    for tid in all_teams:
        df = _pull_all_box_scores(session, tid)
        ewma_df = compute_ewma_series(df)
        if not ewma_df.empty:
            ewma_by_team_game[tid] = ewma_df.set_index("game_id").to_dict("index")
    
    # 4. Insert features
    logger.info("Inserting features...")
    all_games = session.query(Game).filter(Game.status == "final").order_by(Game.game_date.asc(), Game.game_id.asc()).all()
    count = 0
    for game in all_games:
        for tid, opp_id, is_home in [(game.home_team_id, game.away_team_id, True), (game.away_team_id, game.home_team_id, False)]:
            team_ewma = ewma_by_team_game.get(tid, {}).get(game.game_id, {})
            opp_ewma = ewma_by_team_game.get(opp_id, {}).get(game.game_id, {})
            
            # Situational & Ratings
            as_of_date = game.game_date
            prev_date = _get_previous_game_date(session, tid, as_of_date)
            opp_prev_date = _get_previous_game_date(session, opp_id, as_of_date)
            rest = compute_rest_days(as_of_date, prev_date)
            opp_rest = compute_rest_days(as_of_date, opp_prev_date)
            team_rating = _get_rating_as_of(session, tid, as_of_date)
            opp_rating = _get_rating_as_of(session, opp_id, as_of_date)
            
            row = {
                "game_id": game.game_id,
                "team_id": tid,
                "opponent_id": opp_id,
                "game_date": as_of_date,
                "is_home": is_home,
                "glicko_rating": team_rating["rating"],
                "glicko_rd": team_rating["rd"],
                "opp_glicko_rating": opp_rating["rating"],
                "opp_glicko_rd": opp_rating["rd"],
                "ewma_efg_pct": team_ewma.get("ewma_efg_pct"),
                "ewma_tov_pct": team_ewma.get("ewma_tov_pct"),
                "ewma_oreb_pct": team_ewma.get("ewma_oreb_pct"),
                "ewma_ftr": team_ewma.get("ewma_ftr"),
                "opp_ewma_efg_pct": opp_ewma.get("ewma_efg_pct"),
                "opp_ewma_tov_pct": opp_ewma.get("ewma_tov_pct"),
                "opp_ewma_oreb_pct": opp_ewma.get("ewma_oreb_pct"),
                "opp_ewma_ftr": opp_ewma.get("ewma_ftr"),
                "rest_days": rest["rest_days"],
                "is_back_to_back": rest["is_back_to_back"],
                "opp_rest_days": opp_rest["rest_days"],
                "opp_is_back_to_back": opp_rest["is_back_to_back"],
            }
            # Replace NaNs
            for k,v in row.items():
                if pd.isna(v): row[k] = None
                
            stmt = pg_insert(TeamGameFeature).values(**row).on_conflict_do_update(
                index_elements=["game_id", "team_id"],
                set_={k:v for k,v in row.items() if k not in ("game_id", "team_id")}
            )
            session.execute(stmt)
            count += 1
            if count % 1000 == 0:
                session.commit()
                logger.info("features_progress", count=count)
    session.commit()
    logger.info("backfill_features_complete", total_features=count)
    
    # 5. Labels
    logger.info("backfill_labels_start")
    for game in all_games:
        backfill_labels_for_game(session, game)
    session.commit()
    logger.info("backfill_labels_complete", total_games=len(all_games))
    
if __name__ == '__main__':
    run()
