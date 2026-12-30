from datetime import date

from app.scraper import ParliamentScraper, rename_all, DOWNLOAD_PATH
from app.api_scraper import ParliamentApiScraper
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
        print(f"Job {job_id} process complete.")


def run_api_scraper_for_assembly(job_id, sednica_id: int):
    """Same as run_api_scraper, but scrapes a specific assembly (by its
    sednica id from the site) instead of always the latest one."""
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

        assemblies = bot.list_all_assemblies()
        chosen = next((a for a in assemblies if a["id"] == sednica_id), None)
        if chosen is None:
            raise Exception(f"Assembly with id={sednica_id} not found in the latest results")

        bot.select_assembly(chosen)

        update_job(
            db,
            job_id,
            "downloading",
            f"Downloading documents for {bot.assembly.name}"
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
        print(f"Job {job_id} process complete.")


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
        print(f"Job {job_id} process complete.")


def run_api_scraper_backfill(job_id, date_from: date | None = None,
                             date_to: date | None = None):
    """Backfill engine: scrape every historic assembly, not just the latest,
    optionally limited to a date range.
    Uses ParliamentApiScraper.scrape_all_assemblies(), reporting progress
    into the job's message as it moves through each assembly."""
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

        def report_progress(idx, total, name):
            update_job(
                db,
                job_id,
                "downloading",
                f"Assembly {idx}/{total}: {name}"
            )

        summary = bot.scrape_all_assemblies(
            progress_callback=report_progress,
            date_from=date_from,
            date_to=date_to
        )

        update_job(
            db,
            job_id,
            "finished",
            f"Backfill complete: {len(summary['succeeded'])}/{summary['total']} "
            f"assemblies succeeded, {len(summary['failed'])} failed; "
            f"{summary['documents']} documents, {len(summary['errors'])} errors"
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
        print(f"Job {job_id} process complete.")
