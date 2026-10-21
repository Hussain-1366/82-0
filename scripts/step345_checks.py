from src.database import SessionLocal
from src.models.game import Game
from src.models.box_score import TeamBoxScore
from sqlalchemy import func
import datetime

session = SessionLocal()

print("## 3. Foreign-key consistency check")
total_games = session.query(Game).count()
total_box_scores = session.query(TeamBoxScore).count()
print(f"Total rows in games: {total_games}")
print(f"Total rows in team_box_scores: {total_box_scores}")
is_exact_2x = (total_box_scores == 2 * total_games)
print(f"team_box_scores count == 2 * games count exactly: {is_exact_2x}")

from sqlalchemy import text

# Find orphaned box scores
orphans = session.execute(text("""
    SELECT bs.game_id, bs.team_id 
    FROM team_box_scores bs 
    LEFT JOIN games g ON bs.game_id = g.game_id 
    WHERE g.game_id IS NULL
""")).fetchall()
print(f"Orphaned box scores: {len(orphans)}")
if orphans:
    print(f"Sample orphans: {orphans[:5]}")

# Find games with fewer than 2 box scores
missing_bs = session.execute(text("""
    SELECT g.game_id, COUNT(bs.team_id) as bs_count
    FROM games g
    LEFT JOIN team_box_scores bs ON g.game_id = bs.game_id
    GROUP BY g.game_id
    HAVING COUNT(bs.team_id) < 2
""")).fetchall()
print(f"Games with < 2 box scores: {len(missing_bs)}")
if missing_bs:
    print(f"Sample missing_bs: {missing_bs[:5]}")

print("\n## 4. Segment-level breakdown")
boundary_date = datetime.date(2020, 12, 22)

# Kaggle Segment
kag_min, kag_max, kag_count = session.query(
    func.min(Game.game_date), func.max(Game.game_date), func.count(Game.game_id)
).filter(Game.game_date < boundary_date).first()
kag_types = session.query(Game.season_type, func.count(Game.game_id)).filter(Game.game_date < boundary_date).group_by(Game.season_type).all()
print("Kaggle segment (game_date < 2020-12-22):")
print(f"  MIN: {kag_min}, MAX: {kag_max}, COUNT: {kag_count}")
print(f"  By season_type: {kag_types}")

# NBA API Segment
api_min, api_max, api_count = session.query(
    func.min(Game.game_date), func.max(Game.game_date), func.count(Game.game_id)
).filter(Game.game_date >= boundary_date).first()
api_types = session.query(Game.season_type, func.count(Game.game_id)).filter(Game.game_date >= boundary_date).group_by(Game.season_type).all()
print("nba_api segment (game_date >= 2020-12-22):")
print(f"  MIN: {api_min}, MAX: {api_max}, COUNT: {api_count}")
print(f"  By season_type: {api_types}")

# Combined
comb_min, comb_max, comb_count = session.query(
    func.min(Game.game_date), func.max(Game.game_date), func.count(Game.game_id)
).first()
comb_types = session.query(Game.season_type, func.count(Game.game_id)).group_by(Game.season_type).all()
print("Combined total across both segments:")
print(f"  MIN: {comb_min}, MAX: {comb_max}, COUNT: {comb_count}")
print(f"  By season_type: {comb_types}")

print("\n## 5. Boundary seam check (Dec 2020)")
kag_last_5 = session.query(Game).filter(Game.game_date < boundary_date).order_by(Game.game_date.desc()).limit(5).all()
print("Last 5 games before 2020-12-22 (Kaggle):")
for g in reversed(kag_last_5):
    print(f"  {g.game_date} | {g.game_id} | {g.home_team_id} vs {g.away_team_id} | {g.home_score}-{g.away_score}")

api_first_5 = session.query(Game).filter(Game.game_date >= boundary_date).order_by(Game.game_date.asc()).limit(5).all()
print("First 5 games on/after 2020-12-22 (nba_api):")
for g in api_first_5:
    print(f"  {g.game_date} | {g.game_id} | {g.home_team_id} vs {g.away_team_id} | {g.home_score}-{g.away_score}")

session.close()
