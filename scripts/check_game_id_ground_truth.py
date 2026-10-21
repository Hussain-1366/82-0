"""Check ground truth game_ids from NBA API for known dates."""
from nba_api.stats.endpoints import scoreboardv2
import time

DIGIT_MAP = {'1': 'Pre Season', '2': 'Regular Season', '3': 'All-Star', '4': 'Playoffs', '5': 'Play-In'}

dates_to_check = [
    ('2021-03-07', 'mismatch - was 1 game missing'),
    ('2022-02-20', 'All-Star Sunday 2022'),
    ('2023-02-19', 'All-Star Sunday 2023'),
    ('2022-09-30', 'Preseason'),
    ('2022-10-06', 'Preseason'),
    ('2022-05-02', 'Playoffs 2022'),
    ('2023-05-07', 'Playoffs 2023'),
    ('2022-01-15', 'Mid-season regular'),
    ('2021-12-10', 'Mid-season regular'),
]

for d, label in dates_to_check:
    try:
        sb = scoreboardv2.ScoreboardV2(game_date=d)
        data = sb.get_normalized_dict()
        games = data.get('GameHeader', [])
        print(f'--- {d} [{label}] ---')
        for g in games:
            gid = g['GAME_ID']
            digit = gid[2] if len(gid) >= 3 else '?'
            derived = DIGIT_MAP.get(digit, 'UNKNOWN')
            status = g.get('GAME_STATUS_TEXT', '').strip()
            print(f'  game_id={gid}  digit3={digit}  derived_type={derived}  api_status={status}')
        if not games:
            print('  [NO GAMES FROM SCOREBOARD]')
    except Exception as e:
        print(f'--- {d} [{label}] --- ERROR: {e}')
    time.sleep(1)
