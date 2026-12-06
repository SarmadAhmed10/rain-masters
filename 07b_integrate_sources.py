"""
Integrate the sources at driver and team level (raw layer -> integrated layer).

The three sources name drivers and teams differently:
  Jolpica    driver_id "max_verstappen", constructor_id "red_bull", car number
  Wikipedia  "Max Verstappen", "Red Bull Racing-Honda RBPT", car number ("No.")
  OpenF1     driver_number 1, "Max VERSTAPPEN", "VER", team_name "Red Bull Racing"

The car number is the one key all three share, and inside one race it is unique.
So a row is matched on (season, round, car number):
  Wikipedia classification row  -> Jolpica result (same season, round, number)
  OpenF1 driver of a session    -> Jolpica result (session matched to the race by
                                   year and date within one day, as in 08)

Collections written (MongoDB, database rain_masters):
  driver_mapping       one document per Jolpica driver_id, with every name, code,
                       number and country seen for that driver in the three sources
  team_mapping         one document per Jolpica constructor_id, with every team
                       name seen in the three sources and the seasons
  results_integrated   jolpica_results plus the matched Wikipedia row, and
                       status_final: when Jolpica says only "Retired", the cause
                       from Wikipedia's Time/Retired column (e.g. "Gearbox")

Run: docker compose run --rm app python 07b_integrate_sources.py
(after 07_load_raw_to_mongo.py)
"""
import os
import re
from collections import defaultdict
from datetime import date

from pymongo import MongoClient

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27018")
DB_NAME = "rain_masters"

GENERIC_STATUS = {"Retired"}          # Jolpica status that gives no cause
NOT_A_CAUSE = re.compile(             # Wikipedia Time/Retired values that are not a cause
    r"^(\+|\d|ret$|retired$|dnf$|did not finish$)|:|\blaps?\b", re.IGNORECASE)


def car_number(text):
    """Wikipedia "No." cell -> int, or None if it is not a plain number."""
    text = (text or "").strip()
    return int(text) if text.isdigit() else None


def unique_index(rows, key):
    """{key: row} for keys that appear once; keys seen twice are dropped (no guess)."""
    seen = defaultdict(list)
    for r in rows:
        k = key(r)
        if k is not None and k[-1] is not None:
            seen[k].append(r)
    return {k: v[0] for k, v in seen.items() if len(v) == 1}


def wikipedia_cause(time_retired):
    """The retirement cause from the Time/Retired cell, or None for a time/gap/lap count."""
    t = (time_retired or "").strip()
    return None if not t or NOT_A_CAUSE.search(t) else t


# ---------------- 1. Wikipedia -> Jolpica ----------------
def match_wikipedia(results, wiki_parsed):
    wiki_rows = [{"season": p["season"], "round": p["round"], **row}
                 for p in wiki_parsed for row in (p.get("classification") or [])]
    wiki_idx = unique_index(wiki_rows, lambda w: (w["season"], w["round"], car_number(w["no"])))
    jol_idx = unique_index(results, lambda r: (r["season"], r["round"], r.get("number")))
    matches = {k: wiki_idx[k] for k in jol_idx if k in wiki_idx}
    return matches, len(wiki_rows)


# ---------------- 2. OpenF1 -> Jolpica ----------------
def match_openf1(results, races, openf1_raw):
    race_dates = {(r["season"], r["round"]): date.fromisoformat(r["date"]) for r in races}
    drivers_by_session = {r["params"]["session_key"]: r["data"] or []
                          for r in openf1_raw if r["endpoint"] == "drivers"}
    jol_idx = unique_index(results, lambda r: (r["season"], r["round"], r.get("number")))
    matches, total = {}, 0
    for rec in openf1_raw:
        if rec["endpoint"] != "sessions":
            continue
        for s in rec["data"] or []:
            if s.get("is_cancelled") or s["session_key"] not in drivers_by_session:
                continue
            d = date.fromisoformat(s["date_start"][:10])
            race = [k for k, rd in race_dates.items() if k[0] == s["year"] and abs((rd - d).days) <= 1]
            if len(race) != 1:
                continue
            for drv in drivers_by_session[s["session_key"]]:
                total += 1
                key = (*race[0], drv.get("driver_number"))
                if key in jol_idx:
                    matches[key] = drv
    return matches, total


# ---------------- 3. mapping tables ----------------
def build_mappings(results, wiki_m, of1_m):
    drivers = defaultdict(lambda: defaultdict(set))
    teams = defaultdict(lambda: defaultdict(set))
    for r in results:
        key = (r["season"], r["round"], r.get("number"))
        d, t = drivers[r["driver_id"]], teams[r["constructor_id"]]
        if r.get("driver_code"):
            d["jolpica_codes"].add(r["driver_code"])
        d["numbers"].add(r.get("number"))
        d["seasons"].add(r["season"])
        t["jolpica_names"].add(r["constructor_name"])
        t["seasons"].add(r["season"])
        if key in wiki_m:
            w = wiki_m[key]
            if w.get("driver"):
                d["wikipedia_names"].add(w["driver"])
            if w.get("constructor"):
                t["wikipedia_names"].add(w["constructor"])
        if key in of1_m:
            o = of1_m[key]
            for field, target in [("full_name", "openf1_names"), ("name_acronym", "openf1_codes"),
                                  ("country_code", "openf1_country_codes")]:
                if o.get(field):
                    d[target].add(o[field])
            if o.get("team_name"):
                t["openf1_names"].add(o["team_name"])

    def to_docs(groups, id_field):
        return [{id_field: k, **{f: sorted(v, key=str) for f, v in fields.items()}}
                for k, fields in sorted(groups.items())]
    return to_docs(drivers, "driver_id"), to_docs(teams, "constructor_id")


# ---------------- 4. results with Wikipedia fields and cause ----------------
def integrate_results(results, wiki_m):
    out, generic, filled = [], 0, 0
    for r in results:
        key = (r["season"], r["round"], r.get("number"))
        w = wiki_m.get(key)
        doc = {**r,
               "wiki_driver": w.get("driver") if w else None,
               "wiki_constructor": w.get("constructor") if w else None,
               "wiki_laps": w.get("laps") if w else None,
               "wiki_time_retired": w.get("time_retired") if w else None,
               "status_final": r["status"], "status_source": "jolpica"}
        if r["status"] in GENERIC_STATUS:
            generic += 1
            cause = wikipedia_cause(w.get("time_retired")) if w else None
            if cause:
                doc["status_final"], doc["status_source"] = cause, "wikipedia"
                filled += 1
        out.append(doc)
    return out, generic, filled


def main():
    db = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)[DB_NAME]
    print("Reading collections ...")
    results = list(db.jolpica_results.find({}, {"_id": 0}))
    races = list(db.jolpica_races.find({}, {"_id": 0}))
    wiki = list(db.wikipedia_parsed.find({}, {"_id": 0, "season": 1, "round": 1, "classification": 1}))
    openf1 = list(db.openf1_raw.find({"endpoint": {"$in": ["sessions", "drivers"]}}, {"_id": 0}))

    wiki_m, wiki_rows = match_wikipedia(results, wiki)
    of1_m, of1_rows = match_openf1(results, races, openf1)
    driver_docs, team_docs = build_mappings(results, wiki_m, of1_m)
    integrated, generic, filled = integrate_results(results, wiki_m)

    for name, docs in [("driver_mapping", driver_docs), ("team_mapping", team_docs),
                       ("results_integrated", integrated)]:
        db[name].delete_many({})
        db[name].insert_many(docs)
        print(f"{name:20s} {len(docs):>7,} documents")

    print(f"\nWikipedia rows matched to Jolpica: {len(wiki_m):,} of {wiki_rows:,}")
    print(f"OpenF1 driver rows matched:        {len(of1_m):,} of {of1_rows:,}")
    print(f"Jolpica results with a Wikipedia row: {len(wiki_m):,} of {len(results):,}")
    print(f"\n'Retired' with no cause in Jolpica: {generic}, cause filled from Wikipedia: {filled}")
    since = [x for x in integrated if x["season"] >= 2023 and x["status"] in GENERIC_STATUS]
    print(f"  since 2023: {len(since)}, filled: {sum(x['status_source'] == 'wikipedia' for x in since)}")
    print("\nStill no cause (first 10):")
    for x in [x for x in integrated if x["status_final"] in GENERIC_STATUS][:10]:
        print(f"  {x['season']} r{x['round']:>2} #{x.get('number')} {x['driver_id']}: wiki={x['wiki_time_retired']!r}")


if __name__ == "__main__":
    main()
