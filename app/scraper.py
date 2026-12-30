import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as ec
from selenium.webdriver.common.action_chains import ActionChains
from selenium.common.exceptions import (NoSuchElementException,
                                        StaleElementReferenceException,
                                        TimeoutException,
                                        ElementClickInterceptedException)
from time import sleep
from random import uniform
import os
import re
from dotenv import load_dotenv
from app.crud import (
    get_assembly,
    create_assembly,
    get_agenda_item,
    create_agenda_item,
    document_exists,
    create_document
)

load_dotenv()

CHROME_DRIVER_PATH = os.environ.get('CHROME_DRIVER_PATH')
NAME = os.environ.get('NAME')
PASSWORD = os.environ.get('PASSWORD')

DOWNLOAD_PATH = os.path.join(os.path.expanduser("~"), "Downloads", "sednica")
os.makedirs(DOWNLOAD_PATH, exist_ok=True)


def human_type(element, text):
    for char in text:
        element.send_keys(char)
        sleep(uniform(0.05, 0.2))


def human_click(driver, element, retries=3):
    for attempt in range(1, retries + 1):
        try:
            ActionChains(driver).move_to_element(element).pause(uniform(0.3, 0.8)).click().perform()
            return
        except (ElementClickInterceptedException, StaleElementReferenceException) as e:
            print(f"    Click blocked/stale (attempt {attempt}/{retries}): {e.__class__.__name__}")
            sleep(uniform(1, 2))
            # if it's stale, the caller's element reference is dead -- can't recover it here,
            # so this mainly helps with "intercepted" cases where the same element is still valid
    raise TimeoutException(f"Could not click element after {retries} attempts")


def clean_filename(name: str) -> str:
    name = name.replace("+", " ")
    name = re.sub(r' +', ' ', name).strip()
    name = re.sub(r'^[A-Z]+\s*-\s*', '', name)
    name = re.sub(r' +', ' ', name).strip()
    name = name[0].upper() + name[1:] if name else name
    return name


def rename_all(path: str):
    """Recursively rename downloaded files inside every item subfolder."""
    for root, dirs, files in os.walk(path):
        for filename in files:
            if filename == "title.txt":
                continue  # don't touch our metadata file

            filepath = os.path.join(root, filename)
            base, ext = os.path.splitext(filename)
            new_name = clean_filename(base) + ext
            new_path = os.path.join(root, new_name)

            if filepath != new_path:
                os.rename(filepath, new_path)
                print(f"  {filename} → {new_name}")


def sanitize_filename(name: str, max_bytes: int = 200) -> str:
    """Strip illegal characters and truncate to a safe byte length for the filesystem."""
    name = re.sub(r'[\\/*?:"<>|]', "", name)
    name = re.sub(r'\s+', " ", name).strip()

    # Truncate by UTF-8 byte length, not character count
    encoded = name.encode("utf-8")
    if len(encoded) > max_bytes:
        encoded = encoded[:max_bytes]
        # avoid cutting in the middle of a multibyte character
        name = encoded.decode("utf-8", errors="ignore")

    return name.strip()


class ParliamentScraper:
    def __init__(self, db=None):
        self.wait = None
        self.driver = None
        self.db = db
        self.start_browser()
        self.assembly = None

    def start_browser(self):
        options = uc.ChromeOptions()
        options.add_argument("--start-maximized")

        prefs = {
            "download.default_directory": DOWNLOAD_PATH,
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
        }

        options.add_experimental_option("prefs", prefs)

        self.driver = uc.Chrome(
            options=options,
            version_main=149
        )
        self.wait = WebDriverWait(self.driver, 35)

    def open_login_page(self):
        self.driver.delete_all_cookies()
        self.driver.get(
            "https://esednica.novisad.rs/public/#/login"
        )

    def restart_browser(self):
        print("Restarting browser...")
        try:
            self.driver.quit()
        except Exception:
            pass

        sleep(2)

        self.start_browser()

        sleep(uniform(2, 4))

    def check_logged_in(self):
        try:
            self.wait.until(
                ec.presence_of_element_located(
                    (By.CSS_SELECTOR, "a[href='#/sednice']")
                )
            )
            return True

        except (TimeoutException,
                NoSuchElementException,
                StaleElementReferenceException
                ) as e:
            print(f"Login failed: {e}")
            return False

    def login(self, retries=3):

        login_url = "https://esednica.novisad.rs/public/#/login"

        for attempt in range(1, retries + 1):

            print(f"Login attempt {attempt}/{retries}")

            try:
                self.driver.get(login_url)

                sleep(uniform(2, 4))

                username_input = self.wait.until(
                    ec.presence_of_element_located((By.ID, "username"))
                )

                human_click(self.driver, username_input)
                username_input.clear()
                human_type(username_input, NAME)

                sleep(uniform(0.5, 1.5))

                password_input = self.driver.find_element(By.ID, "password")

                human_click(self.driver, password_input)
                password_input.clear()
                human_type(password_input, PASSWORD)

                sleep(uniform(0.5, 1.5))

                login_button = self.driver.find_element(
                    By.CSS_SELECTOR,
                    "button.btn.btn-default[type='submit']"
                )

                human_click(self.driver, login_button)

                # verify login succeeded
                if self.check_logged_in():
                    print("Login successful")
                    return

                raise Exception("Login rejected by website")

            except Exception as e:
                print(f"Login failed: {e}")

                if attempt < retries:
                    self.restart_browser()

                else:
                    raise Exception(
                        "All login attempts failed"
                    )

    def choose_latest_assembly(self):
        session_link = self.wait.until(
            ec.element_to_be_clickable((By.CSS_SELECTOR, "a[href='#/sednice']"))
        )
        human_click(self.driver, session_link)
        sleep(uniform(0.5, 1.5))

        rows = self.wait.until(
            ec.presence_of_all_elements_located((By.CSS_SELECTOR, "tr.item-click"))
        )

        if not rows:
            raise Exception("No assemblies found")

        latest = rows[1]
        cells = latest.find_elements(By.TAG_NAME, "td")

        name = cells[1].find_element(By.TAG_NAME, "div").text.strip()

        human_click(self.driver, latest)

        self.assembly = get_assembly(self.db, name)

        if self.assembly is None:
            self.assembly = create_assembly(self.db, name)

        return self.assembly

    def get_item_title(self):
        """Grab the item's title from the 'Назив' row inside the currently open item detail view."""
        title_element = self.wait.until(ec.presence_of_element_located(
            (By.XPATH, "//tr[td[normalize-space(text())='Назив']]/td[2]")
        ))
        return title_element.text.strip()

    def set_download_directory(self, path: str):
        """Redirect Chrome's downloads to a specific folder via CDP."""
        os.makedirs(path, exist_ok=True)
        self.driver.execute_cdp_cmd("Page.setDownloadBehavior", {
            "behavior": "allow",
            "downloadPath": path
        })

    def click_download_with_retry(self, panel_name, j, retries=3):
        for attempt in range(1, retries + 1):
            try:
                panel_table = self.driver.find_element(
                    By.XPATH,
                    f"//div[contains(@class,'panel-heading') and contains(normalize-space(text()),"
                    f"'{panel_name}')]/following-sibling::table"
                )
                files = panel_table.find_elements(By.CSS_SELECTOR, ".fa.fa-download")
                human_click(self.driver, files[j])
                return True
            except (StaleElementReferenceException, ElementClickInterceptedException, IndexError) as e:
                print(f"    Retry {attempt}/{retries} for download click: {e.__class__.__name__}")
                sleep(uniform(1, 2))
        print(f"    Giving up on file {j} in '{panel_name}' after {retries} attempts")
        return False

    def download_docs(self, base_dir: str = DOWNLOAD_PATH):
        self.wait.until(ec.presence_of_element_located((By.CSS_SELECTOR, ".td-action")))
        total_items = len(self.driver.find_elements(By.CSS_SELECTOR, ".td-action"))
        print(f"Found {total_items} items at the assembly session.")

        main_window = self.driver.current_window_handle
        os.makedirs(base_dir, exist_ok=True)

        for i in range(1, total_items + 1):
            item = self.wait.until(ec.element_to_be_clickable(
                (By.XPATH, f"(//i[contains(@class,'fa-info-circle')])[{i}]")
            ))
            human_click(self.driver, item)

            # Grab the title now that we're inside the item detail view
            title_text = self.get_item_title()
            folder_name = f"{i}. {sanitize_filename(title_text, max_bytes=200 - len(str(i)) - 1)}"
            item_folder = os.path.join(base_dir, folder_name)
            os.makedirs(item_folder, exist_ok=True)
            agenda = get_agenda_item(
                self.db,
                self.assembly.id,
                i
            )
            if agenda is None:
                agenda = create_agenda_item(
                    self.db,
                    self.assembly.id,
                    i,
                    title_text
                )

            with open(os.path.join(item_folder, "title.txt"), "w", encoding="utf-8") as f:
                f.write(title_text)

            # Redirect downloads for this item into its own folder
            self.set_download_directory(item_folder)

            panels = ["Документа", "Прилози"]
            for panel_name in panels:
                sleep(uniform(0.5, 1.5))
                try:
                    panel_table = self.driver.find_element(
                        By.XPATH,
                        f"//div[contains(@class,'panel-heading') and contains(normalize-space(text()),"
                        f"'{panel_name}')]/following-sibling::table"
                    )
                except NoSuchElementException:
                    print(f"  No table found under '{panel_name}' for item {i}, skipping.")
                    continue

                files = panel_table.find_elements(By.CSS_SELECTOR, ".fa.fa-download")
                total_files = len(files)
                print(f"  Found {total_files} file(s) under '{panel_name}' for item {i} -> {folder_name}")

                for j in range(total_files):
                    # check files before download
                    before_download = set(os.listdir(item_folder))
                    if not self.click_download_with_retry(panel_name, j):
                        continue  # skip this file, move to the next one, don't crash the scraper

                    sleep(uniform(2, 3))

                    # check files after download
                    after_download = set(os.listdir(item_folder))

                    new_files = after_download - before_download

                    if new_files:
                        old_filename = new_files.pop()
                        old_path = os.path.join(
                            item_folder,
                            old_filename
                        )

                        base, ext = os.path.splitext(old_filename)
                        new_filename = clean_filename(base) + ext
                        new_path = os.path.join(
                            item_folder,
                            new_filename
                        )
                        os.rename(old_path, new_path)
                        print(f"    Renamed: {old_filename} → {new_filename}")

                        if not document_exists(self.db, agenda.id, new_filename):
                            storage_path = f"{self.assembly.id}/{agenda.number}/{new_filename}"
                            create_document(
                                self.db,
                                agenda.id,
                                new_filename,
                                storage_path
                            )

                    else:
                        print("    No new file detected")

                    self.driver.switch_to.window(main_window)

            return_button = self.wait.until(
                ec.presence_of_element_located((By.CSS_SELECTOR, ".fa.fa-reply"))
            )
            self.driver.execute_script("arguments[0].click();", return_button)
            sleep(uniform(0.5, 1.5))

    def logout(self):
        try:
            logout_button = WebDriverWait(self.driver, 5).until(
                ec.element_to_be_clickable(
                    (By.XPATH, "//button[contains(text(),'Logout')]")
                )
            )
            human_click(self.driver, logout_button)
        except Exception as e:
            print(f"Logout skipped: {e}")
