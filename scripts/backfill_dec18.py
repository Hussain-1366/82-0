import asyncio
import datetime
from src.database import SessionLocal
from src.ingestion.game_fetcher import fetch_and_store_games_for_date

async def main():
    session = SessionLocal()
    await fetch_and_store_games_for_date(session, datetime.date(2025, 12, 18))
    session.close()

if __name__ == '__main__':
    asyncio.run(main())
