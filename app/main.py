from fastapi import FastAPI, BackgroundTasks, Depends
import uuid
from datetime import date
from app.database import engine, get_db
from app.models import Base
from sqlalchemy.orm import Session
from app.tasks import run_scraper, run_api_scraper, run_api_scraper_for_assembly, run_api_scraper_backfill
from app.status import create_job, get_job
from app.api_scraper import ParliamentApiScraper

Base.metadata.create_all(bind=engine)

app = FastAPI()


@app.get("/")
def home():
    return {
        "message": "Parliament scraper API"
    }


@app.get("/assemblies")
def list_assemblies(db: Session = Depends(get_db)):
    """List ALL available assemblies (sessions) to choose from, newest first."""
    bot = ParliamentApiScraper(db)
    bot.login()
    assemblies = bot.list_all_assemblies()
    return [
        {"id": a["id"], "naziv": a["naziv"], "brojSednice": a["brojSednice"],
         "statusSednice": a["statusSednice"]}
        for a in assemblies
    ]


@app.post("/start")
def start_scraper(
        background_tasks: BackgroundTasks,
        use_api: bool = False,
        sednica_id: int | None = None,
        db: Session = Depends(get_db)
):
    job_id = str(uuid.uuid4())
    create_job(db, job_id)

    if sednica_id is not None:
        # Specific assembly requested -- only supported on the API scraper for now.
        background_tasks.add_task(run_api_scraper_for_assembly, job_id, sednica_id)
        scraper_used = "api"
    else:
        task = run_api_scraper if use_api else run_scraper
        background_tasks.add_task(task, job_id)
        scraper_used = "api" if use_api else "selenium"

    return {
        "job_id": job_id,
        "scraper": scraper_used
    }


@app.post("/backfill")
def start_backfill(
        background_tasks: BackgroundTasks,
        date_from: date | None = None,
        date_to: date | None = None,
        db: Session = Depends(get_db)
):
    """Scrape every historic assembly, not just the latest. Limit the range
    with date_from / date_to (YYYY-MM-DD, inclusive). This can take a
    while depending on how many sessions exist -- track progress via
    /status/{job_id}, which reports which assembly is currently being
    processed."""
    job_id = str(uuid.uuid4())
    create_job(db, job_id)
    background_tasks.add_task(run_api_scraper_backfill, job_id, date_from, date_to)

    return {
        "job_id": job_id,
        "scraper": "api",
        "mode": "backfill"
    }


@app.get("/status/{job_id}")
def status(job_id: str, db: Session = Depends(get_db)):
    return get_job(db, job_id)
