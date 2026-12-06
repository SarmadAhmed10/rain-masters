"""
Scrape Wikipedia race articles for every Grand Prix 1980-2026:
- the Weather field of the race infobox
- the race classification table, with the retirement cause of each driver

Steps:
1. Get the list of races and their Wikipedia links from Jolpica (1 request per season).
2. Download each Wikipedia page once and save the raw HTML (raw layer).
   Pages already on disk are not downloaded again, so you can stop and restart.
3. Parse the saved HTML and write one JSON file.

On sprint weekends (2021 onward) the page has two result tables: the sprint and
the race. Only the table under the race heading is used; tables under a heading
that says "sprint" are skipped.

Broken links fixed by hand (URL_FIXES): the Wikipedia link Jolpica gives for the
2026 Barcelona Grand Prix returns 404, because the article is called
"2026 Barcelona-Catalunya Grand Prix". The original link is kept in "jolpica_url".

Output: data/raw/wikipedia_raw/ (HTML + meta per race, Jolpica season lists)
        data/raw/wikipedia_parsed.json
Pages already on disk are not downloaded again, so running it again only re-parses.

Run: docker compose run --rm app python 04_wikipedia_scrape.py
Test on a few races first: main(limit=5)
"""
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

YEARS = range(1980, 2027)
RAW_DIR = Path("data/raw/wikipedia_raw")
OUTPUT = Path("data/raw/wikipedia_parsed.json")
HEADERS = {
    # Wikipedia asks scripts to identify themselves
    "User-Agent": "RainMasters-UniversityProject/1.0 (Data Management course, University of Milano-Bicocca)"
}
WAIT = 1.0  # seconds between requests

# (season, round) -> correct Wikipedia link, where the Jolpica link is broken
URL_FIXES = {
    (2026, 7): "https://en.wikipedia.org/wiki/2026_Barcelona-Catalunya_Grand_Prix",
}


# ---------- 1. race list from Jolpica ----------
def jolpica_season(year):
    """Season race list, saved to disk so it is fetched only once.
    On 429 (Jolpica allows 500 requests per hour) it waits and tries again."""
    path = RAW_DIR / f"jolpica_{year}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    url = f"https://api.jolpi.ca/ergast/f1/{year}.json?limit=100"
    while True:
        r = requests.get(url, timeout=60)
        time.sleep(WAIT)
        if r.status_code == 429:
            wait = int(r.headers.get("Retry-After", 120))
            print(f"  Jolpica rate limit on {year}, waiting {wait} s ...")
            time.sleep(wait)
            continue
        r.raise_for_status()
        path.write_text(r.text, encoding="utf-8")
        return r.json()


def race_list():
    races = []
    for year in YEARS:
        for race in jolpica_season(year)["MRData"]["RaceTable"]["Races"]:
            key = (int(race["season"]), int(race["round"]))
            url = race["url"].replace("http://", "https://")
            rec = {"season": key[0], "round": key[1], "race_name": race["raceName"],
                   "date": race["date"], "url": URL_FIXES.get(key, url)}
            if key in URL_FIXES:
                rec["jolpica_url"] = url          # the broken link, kept for the report
            races.append(rec)
        print(f"{year}: {sum(1 for x in races if x['season'] == year)} races")
    return races


# ---------- 2. download raw HTML ----------
def raw_path(race):
    return RAW_DIR / f"{race['season']}_{race['round']:02d}.html"


def download(race):
    path = raw_path(race)
    meta_path = path.with_suffix(".meta.json")
    if path.exists() and meta_path.exists():
        return json.loads(meta_path.read_text(encoding="utf-8"))
    r = requests.get(race["url"], headers=HEADERS, timeout=60)
    time.sleep(WAIT)
    meta = {
        "url": race["url"],
        "final_url": r.url,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "status": r.status_code,
    }
    if r.status_code == 200:
        path.write_text(r.text, encoding="utf-8")
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return meta


# ---------- 3. parse ----------
def clean(text):
    text = re.sub(r"\[\s*\w+\s*\]", "", text)  # remove footnote marks like [1], [ 1 ] or [a]
    return re.sub(r"\s+", " ", text).strip()


def parse_weather(soup):
    box = soup.find("table", class_="infobox")
    if not box:
        return None
    for th in box.find_all("th"):
        if clean(th.get_text(" ")).lower().startswith("weather"):
            td = th.find_next_sibling("td")
            return clean(td.get_text(" ")) if td else None
    return None


def section_heading(table):
    """Text of the nearest heading above the table, e.g. "Race" or "Sprint classification"."""
    h = table.find_previous(["h2", "h3", "h4"])
    return clean(h.get_text(" ")).lower() if h else ""


def parse_classification(soup):
    """Find the race result table: it has Pos, Laps and a Time/Retired column,
    and is not under a sprint heading. Returns (rows, sprint_tables_skipped)."""
    skipped = 0
    for table in soup.find_all("table", class_="wikitable"):
        rows = table.find_all("tr")
        if not rows:
            continue
        header = [clean(c.get_text(" ")).lower().rstrip(".") for c in rows[0].find_all(["th", "td"])]
        laps_key = "laps" if "laps" in header else "lap"  # some pages say "Lap"
        if not ("pos" in header and laps_key in header and any("retired" in h for h in header)):
            continue
        if "sprint" in section_heading(table):
            skipped += 1
            continue
        col = {h: i for i, h in enumerate(header)}
        retired_col = next(i for i, h in enumerate(header) if "retired" in h)
        result = []
        for tr in rows[1:]:
            cells = [clean(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
            if len(cells) != len(header):  # notes rows like "Fastest lap", "Source"
                continue
            result.append({
                "pos": cells[col["pos"]],
                "no": cells[col["no"]] if "no" in col else None,
                "driver": cells[col["driver"]] if "driver" in col else None,
                "constructor": cells[col["constructor"]] if "constructor" in col else None,
                "laps": cells[col[laps_key]],
                "time_retired": cells[retired_col],
                "grid": cells[col["grid"]] if "grid" in col else None,
            })
        return result, skipped
    return None, skipped


def main(limit=None):
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    races = race_list()
    if limit:
        races = races[:limit]

    out, sprint_skipped = [], 0
    for i, race in enumerate(races, 1):
        meta = download(race)
        weather, classification, skipped = None, None, 0
        if meta["status"] == 200:
            soup = BeautifulSoup(raw_path(race).read_text(encoding="utf-8"), "html.parser")
            for sup in soup.find_all("sup"):  # footnote numbers, e.g. "16 1" -> "16"
                sup.decompose()
            weather = parse_weather(soup)
            classification, skipped = parse_classification(soup)
        sprint_skipped += bool(skipped)
        out.append({**race, **meta, "weather": weather, "classification": classification})
        print(f"[{i}/{len(races)}] {race['season']} {race['race_name']}: "
              f"weather={weather!r}, classification rows={len(classification) if classification else 0}")

    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"\nRaces: {len(out)}")
    print(f"Pages not downloaded: {sum(1 for x in out if x['status'] != 200)}")
    print(f"No weather field: {sum(1 for x in out if not x['weather'])}")
    print(f"No classification table: {sum(1 for x in out if not x['classification'])}")
    print(f"Sprint weekends (sprint table skipped): {sprint_skipped}")
    print(f"Saved to {OUTPUT}")


if __name__ == "__main__":
    main()