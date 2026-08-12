"""
Standalone runner to test ParliamentApiScraper against the real DB,
without touching tasks.py/main.py.
"""

from app.database import SessionLocal, Base, engine
from app.api_scraper import ParliamentApiScraper

Base.metadata.create_all(bind=engine)

db = SessionLocal()
try:
    scraper = ParliamentApiScraper(db)
    scraper.run()
finally:
    db.close()