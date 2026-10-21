"""FastAPI application factory.

Called by Uvicorn as ``src.api.app:create_app`` with the ``--factory`` flag.
Wires up CORS, routers, and the APScheduler-based daily pipeline.
"""

from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.routers import health, teams, games, features
from src.config import get_settings

import structlog

logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan: start/stop the daily pipeline scheduler."""
    settings = get_settings()
    logger.info(
        "82-0 starting",
        log_level=settings.log_level,
        pipeline_schedule=f"{settings.pipeline_schedule_hour:02d}:{settings.pipeline_schedule_minute:02d}",
    )

    # APScheduler will be wired here once src.jobs.daily_pipeline is built.
    # For now, just log that the scheduler slot exists.
    logger.info("scheduler_slot", status="placeholder — pipeline job not yet wired")

    yield

    logger.info("82-0 shutting down")


def create_app() -> FastAPI:
    """Build and return the configured FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title="82-0 NBA Intelligence Platform",
        description="Ratings, predictions, and explainability for NBA games.",
        version="0.1.0",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        lifespan=lifespan,
    )

    # CORS — allow the frontend dev server
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://localhost:5173",
        ],
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    # Mount routers under /api/v1
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(teams.router, prefix="/api/v1")
    app.include_router(games.router, prefix="/api/v1")
    app.include_router(features.router, prefix="/api/v1")

    return app
