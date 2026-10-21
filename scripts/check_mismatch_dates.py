"""Check all 33 mismatch dates from the audit, pulling game_ids from the API and showing their season_type digit."""
from nba_api.stats.endpoints import scoreboardv2
import time

DIGIT_MAP = {'1': 'Pre Season', '2': 'Regular Season', '3': 'All-Star', '4': 'Playoffs', '5': 'Play-In'}

# All 33 mismatched dates from the audit
MISMATCH_DATES = [
    '2021-03-07', '2022-02-20', '2022-09-30', '2022-10-02', '2022-10-06',
    '2022-10-09', '2023-02-19', '2023-10-10', '2023-10-12', '2023-10-15',
    '2023-10-16', '2023-10-17', '2023-10-20', '2024-02-18', '2024-10-04',
    '2024-10-07', '2024-10-10', '2024-10-16', '2025-02-16', '2025-10-03',
    '2025-10-04', '2025-10-06', '2025-10-09', '2025-10-13', '2025-12-16',
    '2026-02-15', '2026-06-03', '2026-06-05', '2026-06-08', '2026-06-10',
    '2026-06-13', '2026-06-16', '2026-06-19',
]

for d in MISMATCH_DATES:
    try:
        sb = scoreboardv2.ScoreboardV2(game_date=d)
        data = sb.get_normalized_dict()
        games = data.get('GameHeader', [])
        if not games:
            print(f'{d}: [NO GAMES FROM SCOREBOARD]')
        for g in games:
            gid = g['GAME_ID']
            digit = gid[2] if len(gid) >= 3 else '?'
            derived = DIGIT_MAP.get(digit, 'UNKNOWN')
            status = g.get('GAME_STATUS_TEXT', '').strip()
            print(f'{d}  game_id={gid}  digit3={digit}  derived={derived}  status={status!r}')
    except Exception as e:
        print(f'{d}: ERROR: {e}')
    time.sleep(1)
