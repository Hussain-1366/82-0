"""CLI entrypoints for the nba_live pipeline.

Commands:
  run      Start the live ingestion worker (Phase 0: archive-only).

Usage::

    python -m nba_live.cli run
    python -m nba_live.cli run --log-level DEBUG
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

import structlog


def _configure_logging(level: str) -> None:
    """Configure structlog for JSON output."""
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, level.upper(), logging.INFO),
    )
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_log_level,
            structlog.stdlib.add_logger_name,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


def cmd_run(args: argparse.Namespace) -> None:
    """Start the live archive worker."""
    from nba_live.config import get_live_settings
    from nba_live.scheduler import run_discovery_loop

    settings = get_live_settings()
    log_level = args.log_level or settings.log_level
    _configure_logging(log_level)

    logger = logging.getLogger("nba_live.cli")
    logger.info("Starting nba_live worker (Phase 0 — archive-only)")

    try:
        asyncio.run(run_discovery_loop())
    except KeyboardInterrupt:
        logger.info("Worker stopped by user (KeyboardInterrupt)")


def cmd_backfill(args: argparse.Namespace) -> None:
    """Backfill completed games for a specific date."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from nba_live.jobs.backfill import run_backfill

    log_level = args.log_level or "INFO"
    _configure_logging(log_level)

    date_str = args.date
    if not date_str:
        date_str = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")

    asyncio.run(run_backfill(date_str))


def cmd_check(args: argparse.Namespace) -> None:
    """Run health checks on pipeline components."""
    from nba_live.jobs.check import run_check

    log_level = args.log_level or "WARNING"
    _configure_logging(log_level)

    passed = asyncio.run(run_check())
    if not passed:
        sys.exit(1)


def cmd_update_state(args: argparse.Namespace) -> None:
    """Incrementally update feature state from finalized games in archive."""
    from nba_live.jobs.update_state import update_feature_state

    log_level = args.log_level or "INFO"
    _configure_logging(log_level)

    res = update_feature_state()
    print(f"\nFeature State Update Summary:")
    print(f"  As of Date:                  {res.get('as_of_date')}")
    print(f"  As of Game ID:               {res.get('as_of_game_id')}")
    print(f"  2026-27 Games Applied:       {res.get('n_games_applied_this_season', 0)}")
    print(f"  Total Games Applied:         {len(res.get('applied_game_ids', []))}\n")


def cmd_status(args: argparse.Namespace) -> None:
    """Show live status of games, predictions, and pipeline health."""
    from nba_live.jobs.status import show_status

    log_level = args.log_level or "WARNING"
    _configure_logging(log_level)

    asyncio.run(show_status())


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="nba_live",
        description="NBA Live data ingestion pipeline",
    )
    parser.add_argument(
        "--log-level",
        default=None,
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Override log level from config",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="Start the live ingestion worker")
    run_parser.set_defaults(func=cmd_run)

    backfill_parser = sub.add_parser("backfill", help="Backfill completed games for a date")
    backfill_parser.add_argument("--date", required=False, default=None, help="Date in YYYY-MM-DD format (defaults to today ET)")
    backfill_parser.set_defaults(func=cmd_backfill)

    check_parser = sub.add_parser("check", help="Run health check on live pipeline components")
    check_parser.set_defaults(func=cmd_check)

    update_state_parser = sub.add_parser("update_state", help="Update feature state from archive")
    update_state_parser.set_defaults(func=cmd_update_state)

    status_parser = sub.add_parser("status", help="Show live status of games, predictions, and pipeline health")
    status_parser.set_defaults(func=cmd_status)

    args = parser.parse_args()

    args.func(args)




if __name__ == "__main__":
    main()
