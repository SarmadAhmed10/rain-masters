"""
Step 01 - Jolpica base data (REST API), 1980-2026.

For every season it downloads, page by page:
  races, results, qualifying, sprint, driver standings, constructor standings
and saves the raw API responses unchanged (raw layer) in two files:
  data/raw/f1_complete_dataset_1980_2014.json
  data/raw/f1_complete_dataset_2015_2026.json

Resume: datasets already saved are skipped, so you can stop and run it again.
Rate limit: Jolpica allows about 500 requests per hour; on 429 the script waits.

Run: docker compose run --rm app python 01_jolpica_base.py
"""
import json
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

BASE_URL = "https://api.jolpi.ca/ergast/f1"
PERIODS = [
    (1980, 2014, Path("data/raw/f1_complete_dataset_1980_2014.json")),
    (2015, 2026, Path("data/raw/f1_complete_dataset_2015_2026.json")),
]
ENDPOINTS = {
    "races": "{year}",
    "results": "{year}/results",
    "qualifying": "{year}/qualifying",
    "sprint": "{year}/sprint",
    "driver_standings": "{year}/driverStandings",
    "constructor_standings": "{year}/constructorStandings",
}
LIMIT = 100
MAX_RETRIES = 8
REQUEST_DELAY = 3
HEADERS = {"User-Agent": "RainMasters-UniversityProject/1.0"}


def save_json(data, path):
    """Write to a temporary file first, then replace, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def load_or_create(path, start, end):
    if path.exists():
        print(f"Existing file found, resuming: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        data.setdefault("metadata", {})
        data.setdefault("seasons", {})
        return data
    print(f"Starting new file: {path}")
    return {"metadata": {"project": "Rain Masters", "source": "Jolpica API",
                         "start_year": start, "end_year": end,
                         "created_at": datetime.now().isoformat()},
            "seasons": {}}


def retry_wait(response, attempt):
    retry_after = response.headers.get("Retry-After")
    if retry_after:
        try:
            return int(retry_after)
        except ValueError:
            try:
                when = parsedate_to_datetime(retry_after)
                return max(1, int((when - datetime.now(when.tzinfo)).total_seconds()))
            except Exception:
                pass
    return min(10 * (2 ** attempt), 300)


def get_page(url, params):
    for attempt in range(MAX_RETRIES):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=45)
            if r.status_code == 429 or r.status_code >= 500:
                wait = retry_wait(r, attempt)
                print(f"  {r.status_code}, waiting {wait} s ...")
                time.sleep(wait)
                continue
            r.raise_for_status()
            time.sleep(REQUEST_DELAY)
            return r.json()
        except requests.RequestException as error:
            if attempt == MAX_RETRIES - 1:
                raise
            wait = min(10 * (2 ** attempt), 300)
            print(f"  request failed ({error}), retrying in {wait} s")
            time.sleep(wait)
    raise RuntimeError("Maximum API retries exceeded")


def fetch_all_pages(endpoint):
    pages, offset = [], 0
    while True:
        page = get_page(f"{BASE_URL}/{endpoint}.json", {"limit": LIMIT, "offset": offset})
        mr = page["MRData"]
        total, limit = int(mr["total"]), int(mr["limit"])
        pages.append(page)
        print(f"  offset {offset} | total {total}")
        offset += limit
        if offset >= total:
            return pages


def extract_period(start, end, path):
    data = load_or_create(path, start, end)
    for year in range(start, end + 1):
        print(f"\n===== SEASON {year} =====")
        season = data["seasons"].setdefault(str(year), {})
        for name, endpoint in ENDPOINTS.items():
            if isinstance(season.get(name), list) and season[name]:
                print(f"skip {name}: already saved")
                continue
            print(f"{year} | {name}")
            try:
                season[name] = fetch_all_pages(endpoint.format(year=year))
            except Exception as error:
                print(f"FAILED {year} {name}: {error}")
                season[name] = {"error": str(error), "last_attempt": datetime.now().isoformat()}
            save_json(data, path)
    data["metadata"]["last_updated"] = datetime.now().isoformat()
    save_json(data, path)
    print(f"\nSaved {path}")


def main():
    for start, end, path in PERIODS:
        extract_period(start, end, path)
    print("\nEXTRACTION FINISHED")


if __name__ == "__main__":
    main()
