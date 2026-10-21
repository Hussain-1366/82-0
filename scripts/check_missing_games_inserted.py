from sqlalchemy import text
from src.database import SessionLocal
session = SessionLocal()
res = session.execute(text("SELECT game_id FROM games WHERE game_id IN ('0022500369', '0022500370')")).fetchall()
print('Found:', res)
session.close()
