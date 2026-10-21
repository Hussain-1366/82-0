"""Verify DB counts and win/loss streaks after ingestion."""
import psycopg

conn = psycopg.connect('postgresql://nba:changeme@localhost:5433/eighty_two_zero', row_factory=psycopg.rows.dict_row)
cur = conn.cursor()

print('--- Table Counts ---')
cur.execute('SELECT count(*) as c FROM games')
print('games:', cur.fetchone()['c'])
cur.execute('SELECT count(*) as c FROM team_box_scores')
print('box_scores:', cur.fetchone()['c'])
cur.execute('SELECT count(*) as c FROM rating_history')
print('ratings:', cur.fetchone()['c'])

print('\n--- Sequences per Team ---')
cur.execute('''
    SELECT 
        tb.team_id, 
        t.abbreviation, 
        COUNT(tb.game_id) as games_played,
        string_agg(CASE WHEN tb.pts > opp.pts THEN 'W' ELSE 'L' END, '' ORDER BY g.game_date ASC) as streak
    FROM team_box_scores tb
    JOIN games g ON g.game_id = tb.game_id
    JOIN teams t ON t.team_id = tb.team_id
    JOIN team_box_scores opp ON opp.game_id = tb.game_id AND opp.team_id != tb.team_id
    WHERE g.status = 'final'
    GROUP BY tb.team_id, t.abbreviation
    ORDER BY games_played DESC
''')
for row in cur.fetchall():
    print(f"{row['abbreviation']} (ID: {row['team_id']}): {row['games_played']} games -> {row['streak']}")
    if 'WWWW' in row['streak'] or 'LLLL' in row['streak']:
        print(f"  ^ Found 4+ game streak: {row['streak']}")

conn.close()
