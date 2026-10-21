import json
from collections import Counter
from src.database import SessionLocal
from src.models.game import Game
from nba_api.stats.endpoints import scoreboardv2
import time

DIGIT_MAP = {'1': 'Preseason', '2': 'Regular Season', '3': 'All-Star', '4': 'Playoffs', '5': 'Play-In', '6': 'In-Season Tournament'}

MISMATCH_DATES = [
    '2021-03-07', '2022-02-20', '2022-09-30', '2022-10-02', '2022-10-06',
    '2022-10-09', '2023-02-19', '2023-10-10', '2023-10-12', '2023-10-15',
    '2023-10-16', '2023-10-17', '2023-10-20', '2024-02-18', '2024-10-04',
    '2024-10-07', '2024-10-10', '2024-10-16', '2025-02-16', '2025-10-03',
    '2025-10-04', '2025-10-06', '2025-10-09', '2025-10-13', '2025-12-16',
    '2026-02-15', '2026-06-03', '2026-06-05', '2026-06-08', '2026-06-10',
    '2026-06-13', '2026-06-16', '2026-06-19',
]

print(f"{'Date':<12} | {'Scoreboard':<10} | {'Excluded':<40} | {'DB Regular':<10} | {'Balanced?'}")
print("-" * 90)

session = SessionLocal()

for d in MISMATCH_DATES:
    try:
        sb = scoreboardv2.ScoreboardV2(game_date=d)
        data = sb.get_normalized_dict()
        games = data.get('GameHeader', [])
        
        scoreboard_games_total = len(games)
        
        excluded_counts = Counter()
        for g in games:
            gid = g['GAME_ID']
            digit = gid[2] if len(gid) >= 3 else '?'
            derived = DIGIT_MAP.get(digit, 'UNKNOWN')
            if derived != 'Regular Season':
                excluded_counts[derived] += 1
                
        # Count from DB
        import datetime
        dt = datetime.date.fromisoformat(d)
        db_regular = session.query(Game).filter(Game.game_date == dt, Game.season_type == 'Regular Season').count()
        
        total_excluded = sum(excluded_counts.values())
        is_balanced = scoreboard_games_total == (total_excluded + db_regular)
        
        excluded_str = ", ".join([f"{k}:{v}" for k, v in excluded_counts.items()]) if excluded_counts else "None"
        
        print(f"{d:<12} | {scoreboard_games_total:<10} | {excluded_str:<40} | {db_regular:<10} | {is_balanced}")
        
        if not is_balanced:
            print("  UNRESOLVED MISMATCH FOUND!")
            print(json.dumps(games, indent=2))
            
    except Exception as e:
        print(f"Error on {d}: {e}")
    time.sleep(1)

session.close()
