"""Seed script — populates the teams table with all 30 NBA teams.

Run once after the initial migration:
    python -m scripts.seed_teams

Uses nba_api's static team list — no API calls, no rate limiting.
Upsert logic makes it safe to re-run.
"""

from sqlalchemy.dialects.postgresql import insert as pg_insert

from src.database import SessionLocal
from src.models.team import Team

# All 30 NBA teams (2024-25 season)
# Source: nba_api.stats.static.teams.get_teams()
NBA_TEAMS = [
    {"team_id": 1610612737, "abbreviation": "ATL", "full_name": "Atlanta Hawks", "conference": "East", "division": "Southeast"},
    {"team_id": 1610612738, "abbreviation": "BOS", "full_name": "Boston Celtics", "conference": "East", "division": "Atlantic"},
    {"team_id": 1610612751, "abbreviation": "BKN", "full_name": "Brooklyn Nets", "conference": "East", "division": "Atlantic"},
    {"team_id": 1610612766, "abbreviation": "CHA", "full_name": "Charlotte Hornets", "conference": "East", "division": "Southeast"},
    {"team_id": 1610612741, "abbreviation": "CHI", "full_name": "Chicago Bulls", "conference": "East", "division": "Central"},
    {"team_id": 1610612739, "abbreviation": "CLE", "full_name": "Cleveland Cavaliers", "conference": "East", "division": "Central"},
    {"team_id": 1610612742, "abbreviation": "DAL", "full_name": "Dallas Mavericks", "conference": "West", "division": "Southwest"},
    {"team_id": 1610612743, "abbreviation": "DEN", "full_name": "Denver Nuggets", "conference": "West", "division": "Northwest"},
    {"team_id": 1610612765, "abbreviation": "DET", "full_name": "Detroit Pistons", "conference": "East", "division": "Central"},
    {"team_id": 1610612744, "abbreviation": "GSW", "full_name": "Golden State Warriors", "conference": "West", "division": "Pacific"},
    {"team_id": 1610612745, "abbreviation": "HOU", "full_name": "Houston Rockets", "conference": "West", "division": "Southwest"},
    {"team_id": 1610612754, "abbreviation": "IND", "full_name": "Indiana Pacers", "conference": "East", "division": "Central"},
    {"team_id": 1610612746, "abbreviation": "LAC", "full_name": "Los Angeles Clippers", "conference": "West", "division": "Pacific"},
    {"team_id": 1610612747, "abbreviation": "LAL", "full_name": "Los Angeles Lakers", "conference": "West", "division": "Pacific"},
    {"team_id": 1610612763, "abbreviation": "MEM", "full_name": "Memphis Grizzlies", "conference": "West", "division": "Southwest"},
    {"team_id": 1610612748, "abbreviation": "MIA", "full_name": "Miami Heat", "conference": "East", "division": "Southeast"},
    {"team_id": 1610612749, "abbreviation": "MIL", "full_name": "Milwaukee Bucks", "conference": "East", "division": "Central"},
    {"team_id": 1610612750, "abbreviation": "MIN", "full_name": "Minnesota Timberwolves", "conference": "West", "division": "Northwest"},
    {"team_id": 1610612740, "abbreviation": "NOP", "full_name": "New Orleans Pelicans", "conference": "West", "division": "Southwest"},
    {"team_id": 1610612752, "abbreviation": "NYK", "full_name": "New York Knicks", "conference": "East", "division": "Atlantic"},
    {"team_id": 1610612760, "abbreviation": "OKC", "full_name": "Oklahoma City Thunder", "conference": "West", "division": "Northwest"},
    {"team_id": 1610612753, "abbreviation": "ORL", "full_name": "Orlando Magic", "conference": "East", "division": "Southeast"},
    {"team_id": 1610612755, "abbreviation": "PHI", "full_name": "Philadelphia 76ers", "conference": "East", "division": "Atlantic"},
    {"team_id": 1610612756, "abbreviation": "PHX", "full_name": "Phoenix Suns", "conference": "West", "division": "Pacific"},
    {"team_id": 1610612757, "abbreviation": "POR", "full_name": "Portland Trail Blazers", "conference": "West", "division": "Northwest"},
    {"team_id": 1610612758, "abbreviation": "SAC", "full_name": "Sacramento Kings", "conference": "West", "division": "Pacific"},
    {"team_id": 1610612759, "abbreviation": "SAS", "full_name": "San Antonio Spurs", "conference": "West", "division": "Southwest"},
    {"team_id": 1610612761, "abbreviation": "TOR", "full_name": "Toronto Raptors", "conference": "East", "division": "Atlantic"},
    {"team_id": 1610612762, "abbreviation": "UTA", "full_name": "Utah Jazz", "conference": "West", "division": "Northwest"},
    {"team_id": 1610612764, "abbreviation": "WAS", "full_name": "Washington Wizards", "conference": "East", "division": "Southeast"},
]


def seed_teams() -> None:
    """Insert or update all 30 NBA teams."""
    session = SessionLocal()
    try:
        for team_data in NBA_TEAMS:
            stmt = pg_insert(Team).values(**team_data).on_conflict_do_update(
                index_elements=["team_id"],
                set_={
                    "abbreviation": team_data["abbreviation"],
                    "full_name": team_data["full_name"],
                    "conference": team_data["conference"],
                    "division": team_data["division"],
                },
            )
            session.execute(stmt)
        session.commit()
        print(f"Seeded {len(NBA_TEAMS)} teams.")
    finally:
        session.close()


if __name__ == "__main__":
    seed_teams()
