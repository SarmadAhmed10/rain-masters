"""
Step 03 - build ONE file with the Jolpica attributes Rain Masters uses, 1980-2026,
from both raw Jolpica files:
  data/raw/f1_complete_dataset_1980_2014.json   (races, results)
  data/raw/f1_complete_dataset_2015_2026.json   (races, results, lap times, pit stops)

Output: data/raw/rain_masters_data.json  (same attributes for every year)

Fields kept per record:
  races      season, round, race_name, date, time, url, circuit_id, lat, long, country
  results    season, round, driver_id, driver_code, given_name, family_name, nationality,
             number, constructor_id, constructor_name, grid, position, laps, points, status
  lap_times  season, round, lap, driver_id, time
  pit_stops  season, round, driver_id, stop, lap, time, duration

Needs steps 01 and 02 first.
Run: docker compose run --rm app python 03_build_rain_masters_data.py
"""
import json
from pathlib import Path

RAW = Path("data/raw")
INPUTS = [RAW / "f1_complete_dataset_1980_2014.json", RAW / "f1_complete_dataset_2015_2026.json"]
OUTPUT = RAW / "rain_masters_data.json"


def races_in(pages):
    out = []
    for page in pages:
        out.extend(page["MRData"]["RaceTable"].get("Races", []))
    return out


def extract(data, races, results, lap_times, pit_stops):
    for season, s in data["seasons"].items():
        for r in races_in(s["races"]):
            loc = r["Circuit"]["Location"]
            races.append({
                "season": int(r["season"]), "round": int(r["round"]),
                "race_name": r["raceName"], "date": r["date"],
                "time": r.get("time"),                 # None for 403 races before 2005
                "url": r["url"], "circuit_id": r["Circuit"]["circuitId"],
                "lat": float(loc["lat"]), "long": float(loc["long"]),
                "country": loc["country"],
            })
        for r in races_in(s["results"]):
            for x in r["Results"]:
                results.append({
                    "season": int(r["season"]), "round": int(r["round"]),
                    "driver_id": x["Driver"]["driverId"],
                    "driver_code": x["Driver"].get("code"),   # None before codes existed
                    "given_name": x["Driver"].get("givenName"),
                    "family_name": x["Driver"].get("familyName"),
                    "nationality": x["Driver"].get("nationality"),
                    "number": int(x["number"]),
                    "constructor_id": x["Constructor"]["constructorId"],
                    "constructor_name": x["Constructor"]["name"],
                    "grid": int(x["grid"]), "position": int(x["position"]),
                    "laps": int(x["laps"]),                     # laps completed
                    "points": float(x["points"]),
                    "status": x["status"],
                })
        for rnd, pages in s.get("lap_times", {}).items():
            for r in races_in(pages):
                for lap in r["Laps"]:
                    for t in lap["Timings"]:
                        lap_times.append({
                            "season": int(r["season"]), "round": int(r["round"]),
                            "lap": int(lap["number"]), "driver_id": t["driverId"],
                            "time": t["time"],
                        })
        for rnd, pages in s.get("pit_stops", {}).items():
            for r in races_in(pages):
                for p in r.get("PitStops", []):
                    pit_stops.append({
                        "season": int(r["season"]), "round": int(r["round"]),
                        "driver_id": p["driverId"], "stop": int(p["stop"]),
                        "lap": int(p["lap"]),
                        "time": p.get("time"),                  # time of day of the stop
                        "duration": p.get("duration"),          # seconds as text, e.g. "22.345"
                    })


def main():
    races, results, lap_times, pit_stops = [], [], [], []
    for path in INPUTS:
        print("Reading", path)
        extract(json.loads(path.read_text(encoding="utf-8")), races, results, lap_times, pit_stops)

    key = lambda x: (x["season"], x["round"])
    races.sort(key=key)
    results.sort(key=key)

    seen = set()
    dup = [k for k in map(key, races) if k in seen or seen.add(k)]
    if dup:
        raise ValueError(f"Duplicate races found: {dup[:5]}")

    out = {"races": races, "results": results, "lap_times": lap_times, "pit_stops": pit_stops}
    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nseasons:   {races[0]['season']}-{races[-1]['season']}")
    print(f"races:     {len(races)}")
    print(f"results:   {len(results)}")
    print(f"lap_times: {len(lap_times)}  (2015-2026 only)")
    print(f"pit_stops: {len(pit_stops)}  (2015-2026 only)")
    print(f"Saved to {OUTPUT}")


if __name__ == "__main__":
    main()