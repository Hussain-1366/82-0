import pandas as pd
from scipy.stats import norm

def main():
    # Load odds to find specific examples
    df = pd.read_csv("data/nba_2008-2026.csv")
    
    # Target 3 games
    # 1. 2026-04-05 OKC vs UTAH (Home favored by 24.5)
    # 2. 2007-11-01 OKC vs PHX (Away favored by 12)
    # 3. Another one, maybe pick'em or small spread.
    
    examples = [
        ("2026-04-05", "okc", "utah", "home", 24.5), # Home heavily favored
        ("2007-11-01", "okc", "phx", "away", 12.0),   # Away heavily favored
        ("2024-03-01", "bos", "dal", "home", 9.0)    # Normal home favorite
    ]
    
    sigma = 13.5
    print("Sanity Check: p_home_win = Phi(spread_close / sigma) where positive spread_close = home favored\n")
    print(f"{'Date':<12} | {'Home':<5} | {'Away':<5} | {'Favored':<8} | {'Raw Spread':<10} | {'spread_close':<12} | {'p_home_win':<10}")
    print("-" * 90)
    
    for date, home, away, favored, raw_spread in examples:
        # Our ingestion logic
        if favored == 'home':
            spread_close = raw_spread
        elif favored == 'away':
            spread_close = -raw_spread
        else:
            spread_close = 0.0
            
        # The corrected probit logic
        p_home_win = norm.cdf(spread_close / sigma)
        
        print(f"{date:<12} | {home:<5} | {away:<5} | {favored:<8} | {raw_spread:<10} | {spread_close:<12} | {p_home_win:.4f}")

if __name__ == "__main__":
    main()
