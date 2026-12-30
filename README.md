# Parliament Scraper

A civic transparency tool that aggregates and organizes City of Novi Sad municipal
assembly agenda items and documents into a searchable, structured archive — making
local government proceedings easier for citizens, journalists, and researchers to
access and review.

## Why

Municipal assembly documents are public, but scattered across a login-gated portal
with inconsistent naming and no easy way to browse or search past sessions. This
project pulls that data into one organized, queryable place.

## How it works

The project went through two architectural phases, both kept in the repo:

1. **Selenium-based scraper** (`scraper.py`) — logs into the portal, clicks through
   each assembly session and agenda item, and downloads attached documents. Built
   with resilience in mind: login retries, popup/modal detection, stale-element
   recovery, and idempotent re-runs so nothing gets downloaded twice.

2. **REST API client** (`api_scraper.py`) — after finding that the portal's frontend
   is backed by an undocumented REST API (discovered via browser DevTools network
   inspection), the scraper was rebuilt as a lightweight `requests`-based client.
   No browser required, far fewer moving parts, and much more reliable than the
   original click-driven approach.

Both scrapers write to the same database, and both are exposed through a FastAPI
backend that runs the scraper as a background job and reports its status.

```
[esednica portal] --(scraper, scheduled)--> [SQLite DB] --(FastAPI, read-only)--> [clients]
```

## Features

- Scrapes assemblies (sessions), agenda items, and their attached documents
- Relational schema (SQLAlchemy) with foreign keys and uniqueness constraints,
  so re-running the scraper never creates duplicates
- Background job processing via FastAPI (`POST /start`, `GET /status/{job_id}`)
- Document download endpoint (`GET /documents/{id}/download`)
- Resilient networking: retries with backoff, request timeouts, resumable
  downloads that skip files already fetched
- Pagination support for browsing historic assemblies, not just the most recent

## Tech stack

Python · FastAPI · SQLAlchemy · SQLite · Selenium · requests · httpx

## Project structure

```
.
├── app/
│   ├── main.py        # FastAPI app and routes
│   ├── tasks.py        # background job entry points (Selenium + API variants)
│   ├── models.py       # SQLAlchemy models: Job, Assembly, AgendaItem, Document
│   ├── crud.py         # DB read/write helpers
│   ├── status.py        # job status helpers
│   └── database.py       # engine / session setup
├── scraper.py          # Selenium-based scraper
├── api_scraper.py       # REST-API-based scraper
└── README.md
```

## Running locally

```bash
git clone https://github.com/pythonpetar-cloud/Parliament-Scraper.git
cd Parliament-Scraper
pip install -r requirements.txt
```

Create a `.env` file with your portal credentials:

```
NAME=your_username
PASSWORD=your_password
```

Start the API:

```bash
uvicorn app.main:app --reload
```

Trigger a scrape:

```bash
curl -X POST "http://localhost:8000/start?use_api=true"
curl http://localhost:8000/status/{job_id}
```

Scrape all assemblies in a date range (both dates optional, inclusive):

```bash
curl -X POST "http://localhost:8000/backfill?date_from=2022-01-01"
```

## What I learned

This project started as browser automation and turned into an exercise in API
discovery — using DevTools to reverse-engineer the site's real REST API, then
rebuilding the scraper around it. Along the way: relational schema design with
proper constraints to keep re-runs safe, background job handling in FastAPI,
and a fair amount of debugging real-world issues (broken merges, mismatched
storage paths, flaky connections) that don't show up in tutorials.

## Status

Actively evolving — next steps include a public read-only browsing interface
and support for scraping a specific historic assembly on demand.
