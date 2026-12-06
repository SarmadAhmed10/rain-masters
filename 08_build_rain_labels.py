"""
Build one wet/dry label per race from each source, and put them side by side.

Reads from MongoDB (database rain_masters):
  wikipedia_parsed    weather field of the race infobox          1980-2026
  openmeteo_raw       hourly precipitation at the circuit         1980-2026
  jolpica_races       race date, start time, circuit              2015-2026
  jolpica_lap_times   lap times      -> slow-lap signal           2015-2026
  jolpica_pit_stops   pit stops      -> pit-cluster signal        2015-2026
  openf1_raw          intermediate / wet tyres used in the race   2023-2026

Writes:
  race_rain_labels    one document per race, with every source's label, its evidence,
                      and the final label

Each label is "wet", "dry" or None (source has no data for that race).

FINAL LABEL RULE (from Q1: each source compared with OpenF1 tyres, 2023-2026)
  1. OpenF1 has data (2023-2026)  -> OpenF1. Intermediate/wet tyres used = ground truth.
  2. laps_pits says wet            -> wet.   Precision 100% in Q1 (never a false alarm).
  3. Wikipedia has a weather field -> Wikipedia. Best single source in Q1
                                      (accuracy 95.6%, recall 72.7%, precision 88.9%).
  4. only Open-Meteo               -> Open-Meteo. Used only when the Wikipedia field is
                                      missing. Window and threshold tuned on OpenF1 in
                                      08a_tune_openmeteo.py (agrees 87/92, wet caught
                                      10/11); before 2005 the start time is estimated.
  otherwise                        -> None (e.g. a race not run yet).
final_source records which step decided.

Run: docker compose run --rm app python 08_build_rain_labels.py
"""
import os
import re
import statistics as st
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from pymongo import MongoClient

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27018")
DB_NAME = "rain_masters"

# ---- thresholds (change here, every one is written into the output) ----
# Open-Meteo window and threshold: tuned on the OpenF1 races by 08a_tune_openmeteo.py
METEO_HOURS_BEFORE = 1      # hours of rain counted before the start
METEO_WET_MM = 0.3          # rain during the race window, millimetres
RACE_HOURS = 2              # race window length after the start
LAP_SLOW_RATIO = 1.05       # race laps 5% slower than the circuit's usual pace
PIT_CLUSTER_DRIVERS = 14    # drivers pitting within 3 laps of each other


# ---------------- 1. Wikipedia: weather text ----------------
WET_WORDS = r"rain|wet|drizzle|shower|damp|thunderstorm|storm|monsoon|torrential|spray"
DRY_EXCEPTIONS = r"(but|though)\s+(remaining|staying|stayed|remained)\s+dry|threatening"


def wikipedia_label(text):
    if not text:
        return None
    t = text.lower()
    if re.search(DRY_EXCEPTIONS, t):
        return "dry"
    return "wet" if re.search(WET_WORDS, t) else "dry"


# ---------------- 2. Open-Meteo: rain in the race window ----------------
def race_start_utc(race_date, race_time, longitude):
    """Jolpica gives the local race date and the UTC start time.
    For night races in the Americas (e.g. Las Vegas) the UTC start falls on the
    next day, so the date is shifted until the local date matches.
    Returns (start, estimated): estimated=True when no start time is known."""
    d = date.fromisoformat(race_date)
    if race_time:
        hh, mm, ss = (int(x) for x in race_time.rstrip("Z").split(":"))
        start = datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=timezone.utc)
        local = start + timedelta(hours=longitude / 15)
        if local.date() < d:
            start += timedelta(days=1)
        elif local.date() > d:
            start -= timedelta(days=1)
        return start, False
    # no start time (many races before 2005): assume 14:00 local solar time
    start = datetime(d.year, d.month, d.day, 14, tzinfo=timezone.utc) - timedelta(hours=longitude / 15)
    return start.replace(minute=0, second=0, microsecond=0), True


def openmeteo_label(rec):
    if not rec or rec.get("status") != 200 or not rec.get("data"):
        return None, {}
    start, estimated = race_start_utc(rec["date"], rec.get("time"), rec["long"])
    end = start + timedelta(hours=RACE_HOURS)
    lo = start - timedelta(hours=METEO_HOURS_BEFORE)
    hourly = rec["data"]["hourly"]
    total, hours = 0.0, 0
    for t, p in zip(hourly["time"], hourly["precipitation"]):
        ts = datetime.fromisoformat(t).replace(tzinfo=timezone.utc)
        # Open-Meteo: the value at ts is the precipitation of the hour BEFORE ts
        if lo < ts <= end + timedelta(minutes=59) and p is not None:
            total += p
            hours += 1
    evidence = {"precip_mm": round(total, 2), "window_start_utc": start.isoformat(),
                "start_time_estimated": estimated, "hours": hours}
    return ("wet" if total >= METEO_WET_MM else "dry"), evidence


# ---------------- 3. Laps + pit stops ----------------
def lap_ms(t):
    p = t.split(":")
    return (int(p[0]) * 60 + float(p[1])) * 1000 if len(p) == 2 else float(p[0]) * 1000


def laps_pits_labels(races, laps, pits):
    """Returns {(season, round): (label, evidence)} for races with lap data."""
    circuit = {(r["season"], r["round"]): r["circuit_id"] for r in races}
    pit_laps = defaultdict(set)      # (season, round) -> {(driver, lap), (driver, lap+1)}
    pit_by_lap = defaultdict(lambda: defaultdict(set))
    for p in pits:
        k = (p["season"], p["round"])
        pit_laps[k].update({(p["driver_id"], p["lap"]), (p["driver_id"], p["lap"] + 1)})
        pit_by_lap[k][p["lap"]].add(p["driver_id"])

    clean = defaultdict(list)
    max_lap = Counter()
    for l in laps:
        k = (l["season"], l["round"])
        max_lap[k] = max(max_lap[k], l["lap"])
        if l["lap"] == 1 or (l["driver_id"], l["lap"]) in pit_laps[k]:
            continue
        ms = lap_ms(l["time"])
        if ms < 400_000:             # drop red-flag laps
            clean[k].append(ms)

    median = {k: st.median(v) for k, v in clean.items() if v}
    by_circuit = defaultdict(list)
    for k, m in median.items():
        by_circuit[circuit.get(k)].append((k, m))

    ratio = {}
    for k, m in median.items():
        others = [o for kk, o in by_circuit[circuit.get(k)] if kk != k]
        if others:
            ratio[k] = m / st.median(others)
    # normalise by season pace (cars get faster or slower with regulations)
    season_med = {s: st.median([v for (ss, _), v in ratio.items() if ss == s])
                  for s in {s for s, _ in ratio}}

    out = {}
    for k in median:
        cluster = max((len(set().union(*(pit_by_lap[k].get(x, set()) for x in range(a, a + 3))))
                       for a in range(2, max_lap[k] + 1)), default=0)
        if k not in ratio:
            out[k] = (None, {"pit_cluster": cluster, "note": "no other year at this circuit"})
            continue
        adj = ratio[k] / season_med[k[0]]
        wet = adj >= LAP_SLOW_RATIO and cluster >= PIT_CLUSTER_DRIVERS
        out[k] = ("wet" if wet else "dry", {"lap_ratio": round(adj, 3), "pit_cluster": cluster})
    return out


# ---------------- 4. OpenF1: wet-weather tyres ----------------
def openf1_labels(openf1_raw, race_dates):
    """Returns {(season, round): (label, evidence)}.
    Sessions are matched to races by year and date (within one day)."""
    sessions = [s for r in openf1_raw if r["endpoint"] == "sessions" for s in (r["data"] or [])]
    by_key = defaultdict(dict)
    for r in openf1_raw:
        if r["endpoint"] != "sessions":
            by_key[r["params"]["session_key"]][r["endpoint"]] = r["data"] or []

    out = {}
    for s in sessions:
        sk = s["session_key"]
        if s.get("is_cancelled") or sk not in by_key:
            continue
        d = date.fromisoformat(s["date_start"][:10])
        match = [k for k, rd in race_dates.items()
                 if k[0] == s["year"] and abs((rd - d).days) <= 1]
        if len(match) != 1:
            continue
        stints = by_key[sk].get("stints", [])
        weather = by_key[sk].get("weather", [])
        wet_tyres = sorted({x["compound"] for x in stints
                            if x.get("compound") in ("INTERMEDIATE", "WET")})
        rain_minutes = sum(1 for w in weather if w.get("rainfall"))
        out[match[0]] = ("wet" if wet_tyres else "dry",
                         {"wet_tyres": wet_tyres, "rain_flag_minutes": rain_minutes,
                          "session_key": sk})
    return out


# ---------------- 5. final label ----------------
def final_label(labels):
    """Returns (final_label, final_source) following the rule in the module docstring."""
    if labels["openf1"] is not None:
        return labels["openf1"], "openf1"
    if labels["laps_pits"] == "wet":
        return "wet", "laps_pits"
    if labels["wikipedia"] is not None:
        return labels["wikipedia"], "wikipedia"
    if labels["openmeteo"] is not None:
        return labels["openmeteo"], "openmeteo"
    return None, None


# ---------------- main ----------------
def main():
    db = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)[DB_NAME]
    print("Reading collections ...")
    wiki = list(db.wikipedia_parsed.find({}, {"_id": 0, "html": 0, "classification": 0}))
    meteo = {(r["season"], r["round"]): r for r in db.openmeteo_raw.find({}, {"_id": 0})}
    races = list(db.jolpica_races.find({}, {"_id": 0}))
    laps = list(db.jolpica_lap_times.find({}, {"_id": 0}))
    pits = list(db.jolpica_pit_stops.find({}, {"_id": 0}))
    of1 = list(db.openf1_raw.find({}, {"_id": 0}))

    race_dates = {(w["season"], w["round"]): date.fromisoformat(w["date"]) for w in wiki}
    lp = laps_pits_labels(races, laps, pits)
    o1 = openf1_labels(of1, race_dates)

    docs = []
    for w in wiki:
        k = (w["season"], w["round"])
        m_label, m_ev = openmeteo_label(meteo.get(k))
        l_label, l_ev = lp.get(k, (None, {}))
        o_label, o_ev = o1.get(k, (None, {}))
        labels = {"wikipedia": wikipedia_label(w.get("weather")), "openmeteo": m_label,
                  "laps_pits": l_label, "openf1": o_label}
        given = [v for v in labels.values() if v]
        final, final_src = final_label(labels)
        docs.append({
            "season": w["season"], "round": w["round"], "race_name": w["race_name"],
            "date": w["date"],
            "labels": labels,
            "n_sources": len(given),
            "n_wet": given.count("wet"),
            "agree": len(set(given)) <= 1 if given else None,
            "final_label": final,
            "final_source": final_src,
            "evidence": {"wikipedia_weather": w.get("weather"), "openmeteo": m_ev,
                         "laps_pits": l_ev, "openf1": o_ev},
            "thresholds": {"meteo_hours_before": METEO_HOURS_BEFORE,
                           "meteo_wet_mm": METEO_WET_MM, "race_hours": RACE_HOURS,
                           "lap_slow_ratio": LAP_SLOW_RATIO,
                           "pit_cluster_drivers": PIT_CLUSTER_DRIVERS},
        })

    db.race_rain_labels.delete_many({})
    db.race_rain_labels.insert_many(docs)

    print(f"\nrace_rain_labels: {len(docs)} races\n")
    for src in ("wikipedia", "openmeteo", "laps_pits", "openf1"):
        c = Counter(d["labels"][src] for d in docs)
        print(f"{src:10s} wet {c['wet']:4d} | dry {c['dry']:4d} | no data {c[None]:4d}")
    fc = Counter((d["final_label"], d["final_source"]) for d in docs)
    print("\nfinal_label (rule: openf1 > laps_pits wet > wikipedia > openmeteo):")
    for (lab, src), n in sorted(fc.items(), key=lambda x: (str(x[0][0]), -x[1])):
        print(f"  {str(lab):4s} from {str(src):10s} {n:4d}")
    multi = [d for d in docs if d["n_sources"] >= 2]
    print(f"\nRaces with 2+ sources: {len(multi)}, all agree: {sum(d['agree'] for d in multi)}, "
          f"disagree: {sum(not d['agree'] for d in multi)}")


if __name__ == "__main__":
    main()
