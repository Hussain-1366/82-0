from src.database import SessionLocal
from sqlalchemy import text
s = SessionLocal()
s.execute(text("UPDATE games SET status = lower(status)"))
s.commit()
print('Updated status successfully')
