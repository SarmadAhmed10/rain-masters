"""
Step 02 - Jolpica lap times and pit stops (REST API), 2015-2026.

Adds two sections to every season of data/raw/f1_complete_dataset_2015_2026.json:
  lap_times  {round: [API pages]}
  pit_stops  {round: [API pages]}
plus advanced_extraction_status {round: COMPLETED | NOT YET RACED | INCOMPLETE}.

Before downloading, each race is VERIFIED: page count, page offsets and number of
records must match the total reported by the API. Verified races are skipped,
so the script can be stopped and run again.

Rate limit: Jolpica allows about 500 requests per hour (one request every ~8 s).
All 2015-2026 races need about 2,350 requests, so a full run takes several hours.

Needs step 01 first (it reads the race list from the same file).
Run: docker compose run --rm app python 02_jolpica_laps_pitstops.py
"""
import json
import math
import time
from datetime import date, datetime
from pathlib import Path

import requests

BASE_URL = "https://api.jolpi.ca/ergast/f1"
DATA_FILE = Path("data/raw/f1_complete_dataset_2015_2026.json")
START_YEAR, END_YEAR = 2015, 2026
LIMIT = 100
REQUEST_DELAY = 8
MAX_RETRIES = 8
HEADERS = {"User-Agent": "RainMasters-UniversityProject/1.0"}

requests_made = 0


# ---------- saving ----------
def save(data):
    """Temporary file first, then replace. No backup copy is written into data/raw,
    because every f1_complete_dataset_*.json file there is loaded into MongoDB."""
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(DATA_FILE)


# ---------- API ----------
def get_page(endpoint, offset):
    global requests_made
    url = f"{BASE_URL}/{endpoint}.json"
    for attempt in range(MAX_RETRIES):
        try:
            r = requests.get(url, params={"limit": LIMIT, "offset": offset},
                             headers=HEADERS, timeout=60)
            if r.status_code == 429:
                wait = int(r.headers.get("Retry-After", 300 * (2 ** attempt)))
                print(f"  429 rate limit, waiting {wait} s")
                time.sleep(wait)
                continue
            if r.status_code >= 500:
                wait = min(60 * (2 ** attempt), 1800)
                print(f"  server error {r.status_code}, waiting {wait} s")
                time.sleep(wait)
                continue
            r.raise_for_status()
            requests_made += 1
            time.sleep(REQUEST_DELAY)
            return r.json()
        except requests.RequestException as error:
            if attempt == MAX_RETRIES - 1:
                raise
            wait = min(60 * (2 ** attempt), 1800)
            print(f"  request error ({error}), retrying in {wait} s")
            time.sleep(wait)
    raise RuntimeError(f"API retries exhausted: {endpoint}")


def fetch_all_pages(endpoint):
    pages, offset, first_total = [], 0, None
    while True:
        page = get_page(endpoint, offset)
        mr = page["MRData"]
        total, limit = int(mr["total"]), int(mr["limit"])
        if int(mr["offset"]) != offset:
            raise RuntimeError(f"unexpected offset {mr['offset']}")
        if first_total is None:
            first_total = total
        elif total != first_total:
            raise RuntimeError("API total changed during download")
        pages.append(page)
        if offset + limit >= total:
            return pages
        offset += limit


# ---------- verification ----------
def count_records(page, endpoint):
    races = page["MRData"].get("RaceTable", {}).get("Races", [])
    if endpoint.endswith("/laps"):
        return sum(len(l.get("Timings", [])) for r in races for l in r.get("Laps", []))
    return sum(len(r.get("PitStops", [])) for r in races)


def verify(pages, endpoint):
    """True when pages are complete: same total and limit, offsets 0,limit,2*limit...,
    and the number of records equals the API total."""
    if not isinstance(pages, list) or not pages:
        return False, 0
    mrs = [p["MRData"] for p in pages]
    totals = {int(m["total"]) for m in mrs}
    limits = {int(m["limit"]) for m in mrs}
    if len(totals) != 1 or len(limits) != 1:
        return False, 0
    total, limit = totals.pop(), limits.pop()
    offsets = [int(m["offset"]) for m in mrs]
    records = sum(count_records(p, endpoint) for p in pages)
    ok = (len(pages) == max(1, math.ceil(total / limit))
          and offsets == [i * limit for i in range(len(pages))]
          and records == total)
    return ok, records


def ensure(container, rnd, endpoint, data):
    ok, n = verify(container.get(rnd), endpoint)
    if ok:
        print(f"  verified {endpoint} ({n} records), skip")
        return True
    print(f"  downloading {endpoint}")
    try:
        pages = fetch_all_pages(endpoint)
    except Exception as error:
        print(f"  FAILED {endpoint}: {error}")
        return False
    ok, n = verify(pages, endpoint)
    if not ok:
        print(f"  verification failed for {endpoint}")
        return False
    container[rnd] = pages
    save(data)
    print(f"  saved {endpoint} ({n} records)")
    return True


# ---------- main ----------
def main():
    if not DATA_FILE.exists():
        raise FileNotFoundError(f"{DATA_FILE} not found - run 01_jolpica_base.py first")
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    start = time.time()
    try:
        for year in range(START_YEAR, END_YEAR + 1):
            season = data["seasons"].get(str(year), {})
            races = [r for p in season.get("races", []) for r in p["MRData"]["RaceTable"]["Races"]]
            print(f"\n===== SEASON {year}: {len(races)} races =====")
            season.setdefault("lap_times", {})
            season.setdefault("pit_stops", {})
            status = season.setdefault("advanced_extraction_status", {})
            for race in races:
                rnd = str(race["round"])
                print(f"{year} R{rnd} {race['raceName']}")
                if date.fromisoformat(race["date"]) > date.today():
                    status[rnd] = "NOT YET RACED"
                    print("  not raced yet, skip")
                    continue
                laps_ok = ensure(season["lap_times"], rnd, f"{year}/{rnd}/laps", data)
                pits_ok = ensure(season["pit_stops"], rnd, f"{year}/{rnd}/pitstops", data)
                status[rnd] = "COMPLETED" if laps_ok and pits_ok else "INCOMPLETE"
        data["metadata"]["laps_pitstops_last_updated"] = datetime.now().isoformat()
    except KeyboardInterrupt:
        print("\nInterrupted - progress saved, run again to resume.")
    finally:
        save(data)
        report(data)
        print(f"\nAPI requests this run: {requests_made}")
        print(f"Time: {round((time.time() - start) / 60, 1)} minutes")


def report(data):
    print("\n===== REPORT =====")
    totals = {"laps": 0, "pits": 0}
    states = {}
    for year in range(START_YEAR, END_YEAR + 1):
        season = data["seasons"].get(str(year), {})
        laps = sum(verify(p, "x/laps")[1] for p in season.get("lap_times", {}).values())
        pits = sum(verify(p, "x/pitstops")[1] for p in season.get("pit_stops", {}).values())
        totals["laps"] += laps
        totals["pits"] += pits
        for s in season.get("advanced_extraction_status", {}).values():
            states[s] = states.get(s, 0) + 1
        print(f"{year} | laps {laps:7} | pit stops {pits:5}")
    print(f"\nTotal lap records: {totals['laps']}")
    print(f"Total pit stops:   {totals['pits']}")
    print(f"Race status:       {states}")


if __name__ == "__main__":
    main()
