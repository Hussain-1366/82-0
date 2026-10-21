import pandas as pd

def main():
    df = pd.read_csv("data/nba_2008-2026.csv")
    
    # Let's find some games from a recent season (e.g., 2023 or 2024)
    # where the spread is very large (e.g. > 10 or < -10)
    
    df['abs_spread'] = df['spread'].abs()
    lopsided = df[df['abs_spread'] >= 12.0].copy()
    
    # Pick a few specific, well-known lopsided matchups if possible, or just the top 3 biggest spreads
    samples = lopsided.sort_values(by='abs_spread', ascending=False).head(5)
    
    print(f"{'Date':<12} | {'Home':<5} | {'Away':<5} | {'Favored':<8} | {'Spread':<8}")
    print("-" * 50)
    away_favored = lopsided[lopsided['whos_favored'] == 'away'].head(5)
    for _, row in away_favored.iterrows():
        print(f"{row['date']:<12} | {row['home']:<5} | {row['away']:<5} | {row['whos_favored']:<8} | {row['spread']:<8}")

if __name__ == "__main__":
    main()
