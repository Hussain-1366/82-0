import pandas as pd
from src.modeling.dataset import load_training_dataset, assert_no_lookahead, FEATURE_COLUMNS, TARGET_COLUMN, META_COLUMNS
from src.database import SessionLocal

def main():
    with SessionLocal() as session:
        df = load_training_dataset(session)
        print('Shape:', df.shape)
        print('Columns:', list(df.columns))
        print('Seasons:', sorted(df['season'].unique()))
        
        if df.empty:
            print("Dataset is empty.")
            return
            
        print('Early season %:', f"{df['is_early_season'].mean():.1%}")
        print('Home win rate:', f"{df['home_won'].mean():.3f}")
        print()
        print(df[FEATURE_COLUMNS + [TARGET_COLUMN, 'is_early_season']].describe().to_string())
        print()
        
        try:
            assert_no_lookahead(df, session, n_samples=min(20, len(df)))
            print('Lookahead check PASSED')
        except AssertionError as e:
            print('Lookahead check FAILED')
            print(e)

if __name__ == "__main__":
    main()
