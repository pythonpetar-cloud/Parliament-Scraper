from app.scraper import ParliamentScraper, rename_all, DOWNLOAD_PATH
from time import sleep
from random import uniform
from app.database import SessionLocal

db = SessionLocal()
bot = ParliamentScraper(db=None)

try:
    bot.login()

    sleep(
        uniform(0.5, 1.5)
    )
    bot.choose_latest_assembly()
    bot.download_docs()

finally:
    bot.logout()
    bot.driver.quit()
    rename_all(DOWNLOAD_PATH)
