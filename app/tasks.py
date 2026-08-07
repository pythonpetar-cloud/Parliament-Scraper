from scraper import ParliamentScraper, rename_all, DOWNLOAD_PATH
from api_scraper import ParliamentApiScraper
from app.status import update_job
from app.database import SessionLocal
from selenium.common.exceptions import (NoSuchElementException,
                                        TimeoutException,
                                        WebDriverException)


def run_scraper(job_id):
    db = SessionLocal()
    bot = None

    try:
        bot = ParliamentScraper(db)
        bot.login()

        update_job(
            db,
            job_id,
            "logging_in",
            "Logging into parliament website"
        )

        bot.choose_latest_assembly()

        update_job(
            db,
            job_id,
            "downloading",
            "Downloading documents"
        )

        bot.download_docs()

        update_job(
            db,
            job_id,
            "finished",
            "Download complete"
        )
    except Exception as e:

        update_job(
            db,
            job_id,
            "error",
            str(e)
        )

    finally:
        if bot:
            bot.logout()  # never raises, no need to wrap it
            try:
                bot.driver.quit()
            except (TimeoutException, NoSuchElementException, WebDriverException) as e:
                print(f"Exception while trying to close webdriver: {e}")
                pass
            rename_all(DOWNLOAD_PATH)
        db.close()


def run_api_scraper(job_id):
    """Same flow as run_scraper, but using the REST-API-based scraper instead
    of Selenium. No browser to clean up, no filenames to rename -- the API
    already returns clean names."""
    db = SessionLocal()
    bot = None

    try:
        bot = ParliamentApiScraper(db)
        bot.login()

        update_job(
            db,
            job_id,
            "logging_in",
            "Logging into parliament website"
        )

        bot.choose_latest_assembly()

        update_job(
            db,
            job_id,
            "downloading",
            "Downloading documents"
        )

        bot.download_docs()

        update_job(
            db,
            job_id,
            "finished",
            "Download complete"
        )
    except Exception as e:

        update_job(
            db,
            job_id,
            "error",
            str(e)
        )

    finally:
        db.close()
