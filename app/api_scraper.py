import os
import re
from datetime import date, datetime
from time import sleep
from random import uniform
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from app.crud import (
    get_assembly,
    create_assembly,
    get_agenda_item,
    create_agenda_item,
    document_exists,
    create_document,
    update_document_path,
)

load_dotenv()
BASE_URL = "https://esednica.novisad.rs"
LOGIN_PATH = "/wo/auth"

NAME = os.environ.get("NAME")
PASSWORD = os.environ.get("PASSWORD")

DOWNLOAD_PATH = os.path.join(os.path.expanduser("~"), "Downloads", "sednica")
os.makedirs(DOWNLOAD_PATH, exist_ok=True)

# Document categories nested inside item detail responses.
DOCUMENT_ARRAY_KEYS = [
    "dokumenta",
    "dokumentaPriloga",
    "dokumentaMisljenja",
    "dokumentaAmandmana",
    "dokumentaDopisa",
    "dokumentaOtpravka",
]


def with_retries(func, *args, retries=3, delay=3, **kwargs):
    """Call func, retrying on network errors (connection drops, timeouts) with a short pause."""
    for attempt in range(1, retries + 1):
        try:
            return func(*args, **kwargs)
        except (requests.ConnectionError, requests.Timeout,
                requests.exceptions.ChunkedEncodingError) as e:
            print(f"    Network error (attempt {attempt}/{retries}): {e}")
            if attempt < retries:
                sleep(delay)
            else:
                raise


def sanitize_filename(name: str, max_bytes: int = 200) -> str:
    """Strip illegal characters and truncate to a safe byte length for the
    filesystem. Keeps document-type prefixes like 'O - ' (Odluka/decision)
    or 'I - ' (Izveštaj/report) intact -- these are meaningful codes, not noise."""
    name = re.sub(r'[\\/*?:"<>|]', "", name)
    name = re.sub(r'\s+', " ", name).strip()

    encoded = name.encode("utf-8")
    if len(encoded) > max_bytes:
        encoded = encoded[:max_bytes]
        name = encoded.decode("utf-8", errors="ignore")

    return name.strip()


def assembly_date(sednica: dict) -> date | None:
    """Planned start date of a session (the API returns epoch milliseconds)."""
    ms = sednica.get("datumPlaniranogPocetka")
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, ZoneInfo("Europe/Belgrade")).date()


def is_placeholder(sednica: dict) -> bool:
    """Dummy entries and future sessions still in preparation. Past sessions
    left as U_PRIPREMI (e.g. VI, 2024-12-30) do have documents, so keep them."""
    if sednica.get("statusSednice") != "U_PRIPREMI":
        return False
    planned = assembly_date(sednica)
    return planned is None or planned > date.today()


def assign_filenames(docs: list[dict]) -> list[tuple[dict, str]]:
    """Pair each distinct document with a filename unique within its item.
    Different documents can share a name; without this the second would
    overwrite the first. The lowest id keeps the plain name, so names are
    stable across re-runs."""
    unique = {d["id"]: d for d in docs}
    used = set()
    result = []
    for doc_id, doc in sorted(unique.items()):
        stem = sanitize_filename(doc["name"])
        filename = f"{stem}.{doc['format']}"
        if filename.casefold() in used:  # macOS filesystem is case-insensitive
            filename = f"{stem} ({doc_id}).{doc['format']}"
        used.add(filename.casefold())
        result.append((doc, filename))
    return result


class ParliamentApiScraper:
    def __init__(self, db=None):
        self.db = db
        self.session = requests.Session()
        # The portal occasionally answers 5xx; retry those GETs with backoff.
        # Connection errors are handled by with_retries().
        self.session.mount("https://", HTTPAdapter(max_retries=Retry(
            total=None, connect=0, read=0, redirect=5, status=4, other=0,
            backoff_factor=2, status_forcelist=[500, 502, 503, 504],
            allowed_methods=["GET"], raise_on_status=False,
        )))
        self.assembly = None

    # ---- Auth ----------------------------------------------------------

    def login(self, retries=3):
        for attempt in range(1, retries + 1):
            print(f"Login attempt {attempt}/{retries}")
            try:
                resp = with_retries(
                    self.session.post,
                    BASE_URL + LOGIN_PATH,
                    json={"username": NAME, "password": PASSWORD},
                    headers={"Accept": "application/json"},
                    timeout=15,
                )
                resp.raise_for_status()
                data = resp.json()

                token = data["token"]
                self.session.headers.update({"x-auth-token": token})

                print(f"Login successful. Logged in as: {data.get('username')}")
                return

            except Exception as e:
                print(f"Login failed: {e}")
                if attempt == retries:
                    raise Exception("All login attempts failed")
                sleep(2)

    # ---- Sessions / assemblies ------------------------------------------

    def list_assemblies(self, page: int = 1, limit: int = 10):
        """Fetch one page of sessions from the API (newest first),
        with placeholder/dummy entries filtered out."""
        search_url = f"{BASE_URL}/wo/ep/public/sednica/search"
        params = {"page": page, "limit": limit, "sorting": "datumPlaniranogPocetka:desc"}

        resp = with_retries(self.session.get, search_url, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        raw = data.get("results", [])
        results = [r for r in raw if not is_placeholder(r)]
        return results, data.get("total", len(raw))

    def list_all_assemblies(self, page_size: int = 25):
        """Fetch every assembly across all pages, not just the first 10.
        Uses the API's own 'total' count to know when to stop."""
        all_results = []
        page = 1

        while True:
            results, total = self.list_assemblies(page=page, limit=page_size)
            all_results.extend(results)

            # Count by page, not by results: placeholders are filtered out.
            if page * page_size >= total:
                break

            page += 1
            sleep(uniform(0.2, 0.5))  # be polite, don't hammer the endpoint

        return all_results

    def select_assembly(self, sednica: dict):
        """Set self.assembly / self._current_sednica_id from a session dict
        (one entry from list_assemblies()), creating the DB row if needed."""
        name = sednica["naziv"]

        self.assembly = get_assembly(self.db, name)
        if self.assembly is None:
            self.assembly = create_assembly(self.db, name)

        self._current_sednica_id = sednica["id"]
        return self.assembly

    def choose_latest_assembly(self):
        """Convenience wrapper: pick the most recent real assembly."""
        assemblies, _ = self.list_assemblies()
        if not assemblies:
            raise Exception("No real assemblies found")

        return self.select_assembly(assemblies[0])

    def scrape_all_assemblies(self, base_dir: str = DOWNLOAD_PATH,
                              progress_callback=None,
                              date_from: date | None = None,
                              date_to: date | None = None):
        """Backfill engine: iterate through historic assemblies (optionally only
        those planned between date_from and date_to, inclusive) and scrape
        each one's agenda items/documents. Failures on one assembly are
        logged and skipped, not fatal to the whole run.

        progress_callback(current_index, total, assembly_name) is called
        before each assembly starts, if provided -- useful for job status
        updates without coupling this method to the job-tracking system.
        """
        assemblies = self.list_all_assemblies()
        if date_from or date_to:
            assemblies = [
                a for a in assemblies
                if (d := assembly_date(a)) is not None
                and (date_from is None or d >= date_from)
                and (date_to is None or d <= date_to)
            ]
        total = len(assemblies)
        print(f"Found {total} historic assemblies to scrape.")

        summary = {"total": total, "succeeded": [], "failed": [],
                   "documents": 0, "errors": []}

        for idx, sednica in enumerate(assemblies, start=1):
            name = sednica["naziv"]
            print(f"\n[{idx}/{total}] {name}")

            if progress_callback:
                try:
                    progress_callback(idx, total, name)
                except Exception as e:
                    print(f"  Progress callback failed (non-fatal): {e}")

            try:
                self.login()  # fresh token, a long backfill can outlive one
                self.select_assembly(sednica)
                stats = self.download_docs(base_dir)
                summary["documents"] += stats["documents"]
                summary["errors"].extend(f"{name}: {e}" for e in stats["errors"])
                summary["succeeded"].append(name)
            except Exception as e:
                self.db.rollback()
                print(f"  ERROR scraping assembly '{name}': {e}")
                summary["failed"].append({"assembly": name, "error": str(e)})
                continue

            sleep(uniform(0.5, 1.2))  # be polite between assemblies

        print(f"\n=== Backfill complete: {len(summary['succeeded'])}/{total} "
              f"succeeded, {len(summary['failed'])} failed, "
              f"{summary['documents']} documents, {len(summary['errors'])} errors ===")
        for error in summary["errors"]:
            print(f"  {error}")
        return summary

    # ---- Agenda items -----------------------------------------------------

    def get_agenda_items(self):
        items_url = f"{BASE_URL}/wo/ep/public/tackaDnevnogReda/sednica/{self._current_sednica_id}/search/sr_RS"
        resp = with_retries(self.session.get, items_url, timeout=15)
        resp.raise_for_status()
        return resp.json()

    def get_item_detail(self, item_id: int):
        detail_url = f"{BASE_URL}/wo/ep/public/tacka/{item_id}"
        resp = with_retries(self.session.get, detail_url, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        all_docs = []
        for key in DOCUMENT_ARRAY_KEYS:
            docs = data.get(key) or []
            for d in docs:
                all_docs.append({**d, "_source": key})

        return data, all_docs

    # ---- Documents ------------------------------------------------------

    def download_document(self, doc: dict, out_dir: str, filename: str) -> str:
        doc_id = doc["id"]
        out_path = os.path.join(out_dir, filename)

        expected_size = doc.get("versionSize")
        if os.path.exists(out_path):
            if not expected_size or os.path.getsize(out_path) == expected_size:
                print(f"    Already have: {filename}, skipping.")
                return out_path
            print(f"    {filename} exists but size mismatch, re-downloading.")

        url = f"{BASE_URL}/wo/ep/public/dokumenti/{doc_id}/download"
        print(f"    Downloading: {filename} ...", flush=True)

        # Write to a .part file and rename when complete, so an interrupted
        # download is never mistaken for a finished one.
        part_path = os.path.join(out_dir, f".{doc_id}.part")

        def fetch():
            with self.session.get(url, timeout=(10, 120), stream=True) as resp:
                resp.raise_for_status()
                size = 0
                with open(part_path, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=1024 * 256):
                        f.write(chunk)
                        size += len(chunk)
            return size

        try:
            downloaded = with_retries(fetch)
            os.replace(part_path, out_path)
        except requests.HTTPError as e:
            # Some documents 401 even via the real UI -- a source-side issue, not ours.
            # Log and skip rather than aborting the whole run.
            print(f"    Failed ({e}), skipping this document.")
            raise
        finally:
            if os.path.exists(part_path):
                os.remove(part_path)

        print(f"    Downloaded: {filename} ({downloaded} bytes)")
        return out_path

    # ---- Main flow --------------------------------------------------------

    def download_docs(self, base_dir: str = DOWNLOAD_PATH):
        if self.assembly is None:
            raise Exception("No assembly selected -- call choose_latest_assembly() first")

        # One subfolder per assembly, so multiple sessions can coexist and be
        # picked from later (e.g. "XIX седница Скупштине Града Новог Сада").
        assembly_folder = sanitize_filename(self.assembly.name, max_bytes=150)
        assembly_dir = os.path.join(base_dir, assembly_folder)
        os.makedirs(assembly_dir, exist_ok=True)

        items = self.get_agenda_items()
        print(f"Found {len(items)} agenda items.")
        stats = {"documents": 0, "errors": []}

        for i, item in enumerate(items, start=1):
            item_id = item["id"]
            title_text = item["naziv"]

            # Always create the folder + title.txt + DB record, regardless
            # of whether this item has any documents -- keeps the on-disk
            # structure representing the full agenda, not just items with
            # downloadable files.
            folder_name = f"{i}. {sanitize_filename(title_text, max_bytes=200 - len(str(i)) - 1)}"
            item_folder = os.path.join(assembly_dir, folder_name)
            os.makedirs(item_folder, exist_ok=True)

            # Full, untruncated title saved separately since the folder name may be shortened.
            with open(os.path.join(item_folder, "title.txt"), "w", encoding="utf-8") as f:
                f.write(title_text)

            agenda = get_agenda_item(self.db, self.assembly.id, i)
            if agenda is None:
                agenda = create_agenda_item(self.db, self.assembly.id, i, title_text)
            elif agenda.title != title_text:
                # The agenda was renumbered on the portal since the last run.
                # Drop the old document rows; they are re-added below under
                # the item they now belong to.
                agenda.title = title_text
                agenda.documents.clear()
                self.db.commit()

            print(f"[{i}/{len(items)}] {title_text[:60]}")

            if not item.get("postojeDokumentiZaTacku"):
                print("  No documents for this item -- folder created, nothing to download.")
                continue

            try:
                _, all_docs = self.get_item_detail(item_id)
            except Exception as e:
                print(f"  ERROR fetching item detail: {e}")
                stats["errors"].append(f"item {i}: {e}")
                continue

            for doc, filename in assign_filenames(all_docs):
                try:
                    self.download_document(doc, item_folder, filename)
                except Exception as e:
                    stats["errors"].append(f"item {i}, {filename}: {e}")
                    continue
                stats["documents"] += 1

                # Store the real relative path (from base_dir) so the file
                # can actually be found again later, e.g. for serving downloads.
                storage_path = os.path.relpath(
                    os.path.join(item_folder, filename), base_dir
                )
                if document_exists(self.db, agenda.id, filename):
                    update_document_path(self.db, agenda.id, filename, storage_path)
                else:
                    create_document(self.db, agenda.id, filename, storage_path)

                sleep(uniform(0.3, 0.8))

            sleep(uniform(0.2, 0.5))

        return stats

    def run(self, base_dir: str = DOWNLOAD_PATH):
        self.login()
        self.choose_latest_assembly()
        self.download_docs(base_dir)


if __name__ == "__main__":
    scraper = ParliamentApiScraper()
    scraper.run()