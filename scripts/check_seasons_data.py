from src.database import SessionLocal
from sqlalchemy import text
s = SessionLocal()
res = s.execute(text("SELECT season, status, COUNT(*) FROM games GROUP BY season, status ORDER BY season")).fetchall()
print('Games status:', res)
