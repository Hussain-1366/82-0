import pandas as pd
from src.database import SessionLocal
from src.models import Team

def main():
    print("Loading CSV...")
    df = pd.read_csv("data/nba_2008-2026.csv")
    
    odds_teams = set(df["home"].unique()) | set(df["away"].unique())
    print(f"Found {len(odds_teams)} distinct team names in odds CSV.")
    
    MAPPING = {
        "gs": "GSW",
        "no": "NOP",
        "ny": "NYK",
        "sa": "SAS",
        "utah": "UTA",
        "wsh": "WAS"
    }

    odds_mapped = {t: MAPPING.get(t, t.upper()) for t in odds_teams}
    
    with SessionLocal() as session:
        db_teams = [t.abbreviation for t in session.query(Team).all()]
        
    db_teams_set = set(db_teams)
    print(f"Found {len(db_teams_set)} distinct team abbreviations in DB.")
    
    print("\n--- Mapped Teams ---")
    mapped = 0
    for original, normalized in sorted(odds_mapped.items()):
        if normalized in db_teams_set:
            print(f"  {original} -> {normalized}")
            mapped += 1
            
    print(f"\nTotal Mapped: {mapped}")
    
    print("\n--- Unmapped Odds Teams ---")
    unmapped = 0
    for original, normalized in sorted(odds_mapped.items()):
        if normalized not in db_teams_set:
            print(f"  {original} -> {normalized} ???")
            unmapped += 1
            
    print(f"\nTotal Unmapped: {unmapped}")

if __name__ == "__main__":
    main()
