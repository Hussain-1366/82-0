"""Bulk verification of lookahead guard across all training data.

Usage:
    python -m scripts.verify_lookahead_bulk
"""

from __future__ import annotations

import sys
import structlog
from src.database import SessionLocal
from src.modeling.dataset import load_training_dataset, assert_no_lookahead

logger = structlog.get_logger()

def main():
    session = SessionLocal()
    try:
        logger.info("loading_full_dataset")
        df = load_training_dataset(session)
        
        if df.empty:
            logger.error("dataset_empty", message="No data found. Ensure Kaggle ingestion and backfill are complete.")
            sys.exit(1)
            
        logger.info("dataset_loaded", rows=len(df), seasons=sorted(df["season"].unique()))
        
        n_samples = min(300, len(df))
        logger.info("running_bulk_lookahead_check", n_samples=n_samples)
        
        # This will independently re-derive EWMA/Glicko from source data
        # and assert they match the precomputed features exactly.
        # It will raise an AssertionError if any lookahead/mismatch is found.
        assert_no_lookahead(df, session, n_samples=n_samples)
        
        logger.info("bulk_lookahead_check_complete", result="PASSED")
    except Exception as e:
        logger.exception("bulk_lookahead_check_failed")
        sys.exit(1)
    finally:
        session.close()

if __name__ == "__main__":
    main()
