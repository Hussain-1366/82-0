from sqlalchemy import text
from src.database import SessionLocal

session = SessionLocal()
count = session.execute(text("SELECT COUNT(*) FROM games WHERE season = '2025-26'")).scalar()
print(f'2025-26 games count: {count}')
session.close()
