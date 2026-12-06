"""
Load every raw source into MongoDB (raw layer), one collection per source.

Database: rain_masters
Collections:
  jolpica_raw       one document per downloaded API page (season, endpoint, round, page)
  openf1_raw        one document per OpenF1 request (sessions, weather, stints, race_control, drivers)
  wikipedia_raw     one document per race: saved HTML + URL, download time, HTTP status
  wikipedia_parsed  one document per race: weather field + classification table
  openmeteo_raw     one document per race: hourly precipitation and temperature
  jolpica_races, jolpica_results, jolpica_lap_times, jolpica_pit_stops
                    the Jolpica attributes the project uses (from rain_masters_data.json)

Each collection is emptied and loaded again, so running it twice gives the same result.

Inside Docker:  docker compose run --rm app python 07_load_raw_to_mongo.py
On your PC:     python 07_load_raw_to_mongo.py   (uses localhost:27018)
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from pymongo import MongoClient

RAW = Path("data/raw")
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27018")  # 27018 = Rain Masters, not the lab
DB_NAME = "rain_masters"
BATCH = 500


def load(db, name, docs):
    """Empty the collection, insert the documents in batches, return the count."""
    col = db[name]
    col.delete_many({})
    loaded_at = datetime.now(timezone.utc).isoformat()
    batch, n = [], 0
    for d in docs:
        d["_loaded_at"] = loaded_at
        batch.append(d)
        if len(batch) == BATCH:
            col.insert_many(batch)
            n += len(batch)
            batch = []
    if batch:
        col.insert_many(batch)
        n += len(batch)
    print(f"{name:18s} {n:>7,} documents")
    return n


def jolpica_docs():
    for path in sorted(RAW.glob("f1_complete_dataset_*.json")):   # 1980_2014 and 2015_2026
        data = json.loads(path.read_text(encoding="utf-8"))
        yield {"kind": "metadata", "file": path.name, **data.get("metadata", {})}
        for season, s in data["seasons"].items():
            for endpoint, value in s.items():
                if endpoint in ("lap_times", "pit_stops"):        # {round: [pages]}
                    for rnd, pages in value.items():
                        for i, page in enumerate(pages):
                            yield {"kind": "page", "season": int(season), "endpoint": endpoint,
                                   "round": int(rnd), "page": i, "response": page}
                elif isinstance(value, list):                      # [pages]
                    for i, page in enumerate(value):
                        yield {"kind": "page", "season": int(season), "endpoint": endpoint,
                               "round": None, "page": i, "response": page}
                else:                                              # status dicts, errors
                    yield {"kind": "other", "season": int(season), "endpoint": endpoint,
                           "value": value}


def openf1_docs():
    for rec in json.loads((RAW / "openf1_raw.json").read_text(encoding="utf-8")):
        yield rec


def wikipedia_raw_docs():
    folder = RAW / "wikipedia_raw"
    for meta_path in sorted(folder.glob("*.meta.json")):
        stem = meta_path.name.replace(".meta.json", "")       # e.g. 2022_07
        season, rnd = stem.split("_")
        html_path = folder / f"{stem}.html"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        yield {"season": int(season), "round": int(rnd), **meta,
               "html": html_path.read_text(encoding="utf-8") if html_path.exists() else None}


def wikipedia_parsed_docs():
    for rec in json.loads((RAW / "wikipedia_parsed.json").read_text(encoding="utf-8")):
        yield rec


def openmeteo_docs():
    for rec in json.loads((RAW / "openmeteo_raw.json").read_text(encoding="utf-8")):
        yield rec


def rain_masters_docs(part):
    for path in sorted(RAW.glob("rain_masters_data*.json")):   # rain_masters_data.json + _1980_2014
        data = json.loads(path.read_text(encoding="utf-8"))
        for rec in data[part]:
            yield rec


def main():
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    db = client[DB_NAME]
    print(f"Connected to {MONGO_URI}, database '{DB_NAME}'\n")

    sources = [
        ("jolpica_raw", jolpica_docs, RAW / "f1_complete_dataset_2015_2026.json"),
        ("openf1_raw", openf1_docs, RAW / "openf1_raw.json"),
        ("wikipedia_raw", wikipedia_raw_docs, RAW / "wikipedia_raw"),
        ("wikipedia_parsed", wikipedia_parsed_docs, RAW / "wikipedia_parsed.json"),
        ("openmeteo_raw", openmeteo_docs, RAW / "openmeteo_raw.json"),
    ]
    for part in ("races", "results", "lap_times", "pit_stops"):
        sources.append((f"jolpica_{part}", lambda p=part: rain_masters_docs(p),
                        RAW / "rain_masters_data.json"))
    for name, docs, path in sources:
        if not path.exists():
            print(f"{name:18s} SKIPPED, not found: {path}")
            continue
        load(db, name, docs())

    print("\nDone.")


if __name__ == "__main__":
    main()
