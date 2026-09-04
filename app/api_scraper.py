import os
import re
from time import sleep
from random import uniform

import requests
from dotenv import load_dotenv

from app.crud import (
    get_assembly,
    create_assembly,
    get_agenda_item,
    create_agenda_item,
    document_exists,
    create_document,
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
        except (requests.ConnectionError, requests.Timeout) as e:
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


class ParliamentApiScraper:
    def __init__(self, db=None):
        self.db = db
        self.session = requests.Session()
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

        results = [r for r in data.get("results", []) if r.get("statusSednice") != "U_PRIPREMI"]
        return results, data.get("total", len(results))

    def list_all_assemblies(self, page_size: int = 25):
        """Fetch every assembly across all pages, not just the first 10.
        Uses the API's own 'total' count to know when to stop."""
        all_results = []
        page = 1

        while True:
            results, total = self.list_assemblies(page=page, limit=page_size)
            all_results.extend(results)

            if len(all_results) >= total or not results:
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
                              progress_callback=None):
        """Backfill engine: iterate through every historic assembly and scrape
        each one's agenda items/documents. Failures on one assembly are
        logged and skipped, not fatal to the whole run.

        progress_callback(current_index, total, assembly_name) is called
        before each assembly starts, if provided -- useful for job status
        updates without coupling this method to the job-tracking system.
        """
        assemblies = self.list_all_assemblies()
        total = len(assemblies)
        print(f"Found {total} historic assemblies to scrape.")

        summary = {"total": total, "succeeded": [], "failed": []}

        for idx, sednica in enumerate(assemblies, start=1):
            name = sednica["naziv"]
            print(f"\n[{idx}/{total}] {name}")

            if progress_callback:
                try:
                    progress_callback(idx, total, name)
                except Exception as e:
                    print(f"  Progress callback failed (non-fatal): {e}")

            try:
                self.select_assembly(sednica)
                self.download_docs(base_dir)
                summary["succeeded"].append(name)
            except Exception as e:
                print(f"  ERROR scraping assembly '{name}': {e}")
                summary["failed"].append({"assembly": name, "error": str(e)})
                continue

            sleep(uniform(0.5, 1.2))  # be polite between assemblies

        print(f"\n=== Backfill complete: {len(summary['succeeded'])}/{total} "
              f"succeeded, {len(summary['failed'])} failed ===")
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

    def download_document(self, doc: dict, out_dir: str) -> str:
        doc_id = doc["id"]
        filename = f"{sanitize_filename(doc['name'])}.{doc['format']}"
        out_path = os.path.join(out_dir, filename)

        expected_size = doc.get("versionSize")
        if os.path.exists(out_path):
            if not expected_size or os.path.getsize(out_path) == expected_size:
                print(f"    Already have: {filename}, skipping.")
                return out_path
            print(f"    {filename} exists but size mismatch, re-downloading.")

        url = f"{BASE_URL}/wo/ep/public/dokumenti/{doc_id}/download"
        print(f"    Downloading: {filename} ...", flush=True)

        try:
            resp = with_retries(self.session.get, url, timeout=(10, 120), stream=True)
            resp.raise_for_status()
        except requests.HTTPError as e:
            # Some documents 401 even via the real UI -- a source-side issue, not ours.
            # Log and skip rather than aborting the whole run.
            print(f"    Failed ({e}), skipping this document.")
            raise

        downloaded = 0
        with open(out_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)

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

            print(f"[{i}/{len(items)}] {title_text[:60]}")

            if not item.get("postojeDokumentiZaTacku"):
                print("  No documents for this item -- folder created, nothing to download.")
                continue

            try:
                _, all_docs = self.get_item_detail(item_id)
            except Exception as e:
                print(f"  ERROR fetching item detail: {e}")
                continue

            for doc in all_docs:
                filename = f"{sanitize_filename(doc['name'])}.{doc['format']}"
                try:
                    self.download_document(doc, item_folder)
                except Exception:
                    continue  # already logged inside download_document

                if not document_exists(self.db, agenda.id, filename):
                    # Store the real relative path (from base_dir) so the file
                    # can actually be found again later, e.g. for serving downloads.
                    storage_path = os.path.relpath(
                        os.path.join(item_folder, filename), base_dir
                    )
                    create_document(self.db, agenda.id, filename, storage_path)

                sleep(uniform(0.3, 0.8))

            sleep(uniform(0.2, 0.5))

    def run(self, base_dir: str = DOWNLOAD_PATH):
        self.login()
        self.choose_latest_assembly()
        self.download_docs(base_dir)


if __name__ == "__main__":
    scraper = ParliamentApiScraper()
    scraper.run()