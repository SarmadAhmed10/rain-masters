"""
Tune the Open-Meteo wet/dry rule on the races where we know the truth.

Ground truth: OpenF1 tyres (intermediate or wet tyres used = wet), 92 races 2023-2026.
The Open-Meteo rule says "wet" when the rain at the circuit around the race start
reaches a threshold. Three settings are tried on a grid:
  HOURS_BEFORE   hours of rain counted before the start (wet track at the start)
  HOURS_AFTER    hours counted after the start
  WET_MM         millimetres of rain needed for "wet"

Score: F1 of the "wet" class (only 11 of 92 races are wet, so plain accuracy would
reward saying "dry" every time). Ties go to the higher accuracy, then the shorter window.

Overfitting check: leave one season out. The best setting is chosen on three seasons
and tested on the fourth; the four test results are added up.

Prints the old rule (before), the best setting (after) and the season check.
The chosen values are then written by hand into 08_build_rain_labels.py.

Run: docker compose run --rm app python 08a_tune_openmeteo.py
"""
import importlib.util
import os
from datetime import date, datetime, timedelta, timezone
from itertools import product
from pathlib import Path

from pymongo import MongoClient

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27018")
DB_NAME = "rain_masters"

OLD = (0, 2, 0.5)                                   # the rule in 08 before tuning
GRID_BEFORE = [0, 1, 2]
GRID_AFTER = [1, 2, 3, 4]
GRID_MM = [0.1, 0.2, 0.3, 0.5, 0.8, 1.0, 1.5, 2.0]

# reuse race_start_utc and openf1_labels from 08, so the rules stay the same
_spec = importlib.util.spec_from_file_location(
    "labels08", Path(__file__).with_name("08_build_rain_labels.py"))
labels08 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(labels08)


def precip(rec, before, after):
    """Rain (mm) from `before` hours before the start to `after` hours after it.
    Same hour convention as 08: the value at ts is the rain of the hour ending at ts."""
    start, _ = labels08.race_start_utc(rec["date"], rec.get("time"), rec["long"])
    lo, hi = start - timedelta(hours=before), start + timedelta(hours=after, minutes=59)
    h = rec["data"]["hourly"]
    return sum(p for t, p in zip(h["time"], h["precipitation"])
               if p is not None and lo < datetime.fromisoformat(t).replace(tzinfo=timezone.utc) <= hi)


def score(rows, setting):
    """rows: [(key, truth, {(before, after): mm})] -> dict of counts and metrics."""
    before, after, mm = setting
    tp = fp = fn = tn = 0
    for _, truth, rain in rows:
        pred = "wet" if rain[(before, after)] >= mm else "dry"
        tp += pred == "wet" and truth == "wet"
        fp += pred == "wet" and truth == "dry"
        fn += pred == "dry" and truth == "wet"
        tn += pred == "dry" and truth == "dry"
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "f1": f1,
            "acc": (tp + tn) / len(rows), "prec": prec, "rec": rec}


def best(rows):
    settings = list(product(GRID_BEFORE, GRID_AFTER, GRID_MM))
    return max(settings, key=lambda s: (round(score(rows, s)["f1"], 6),
                                        round(score(rows, s)["acc"], 6), -(s[0] + s[1])))


def show(name, setting, s, n):
    b, a, mm = setting
    print(f"{name:7s} {b}h before + {a}h after, >= {mm} mm | agrees {s['tp'] + s['tn']}/{n} "
          f"({100 * s['acc']:.1f}%) | wet caught {s['tp']}/{s['tp'] + s['fn']} | "
          f"false wet {s['fp']} | precision {100 * s['prec']:.1f}% | F1 {s['f1']:.2f}")


def main():
    db = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)[DB_NAME]
    meteo = {(r["season"], r["round"]): r for r in db.openmeteo_raw.find({}, {"_id": 0})}
    races = list(db.jolpica_races.find({}, {"_id": 0}))
    of1 = list(db.openf1_raw.find({}, {"_id": 0}))
    race_dates = {(r["season"], r["round"]): date.fromisoformat(r["date"]) for r in races}
    truth = {k: v[0] for k, v in labels08.openf1_labels(of1, race_dates).items()}

    rows = []
    for k, t in sorted(truth.items()):
        rec = meteo.get(k)
        if not rec or rec.get("status") != 200 or not rec.get("data"):
            continue
        rain = {(b, a): precip(rec, b, a) for b, a in product(GRID_BEFORE, GRID_AFTER)}
        rows.append((k, t, rain))
    n = len(rows)
    print(f"Races with OpenF1 truth and Open-Meteo data: {n} "
          f"({sum(r[1] == 'wet' for r in rows)} wet)\n")

    show("BEFORE", OLD, score(rows, OLD), n)
    new = best(rows)
    show("AFTER", new, score(rows, new), n)

    print("\nLeave one season out (choose on 3 seasons, test on the 4th):")
    total = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    for season in sorted({r[0][0] for r in rows}):
        train = [r for r in rows if r[0][0] != season]
        test = [r for r in rows if r[0][0] == season]
        s_best = best(train)
        s = score(test, s_best)
        for c in total:
            total[c] += s[c]
        print(f"  test {season}: chosen {s_best[0]}h+{s_best[1]}h >= {s_best[2]} mm -> "
              f"wet caught {s['tp']}/{s['tp'] + s['fn']}, false wet {s['fp']}, "
              f"agrees {s['tp'] + s['tn']}/{len(test)}")
    print(f"  total: agrees {total['tp'] + total['tn']}/{n}, wet caught "
          f"{total['tp']}/{total['tp'] + total['fn']}, false wet {total['fp']}")

    print("\nRaces still wrong with the AFTER setting:")
    b, a, mm = new
    for k, t, rain in rows:
        pred = "wet" if rain[(b, a)] >= mm else "dry"
        if pred != t:
            print(f"  {k[0]} r{k[1]:>2}: OpenF1 {t}, Open-Meteo {rain[(b, a)]:.1f} mm -> {pred}")

    print(f"\nWrite into 08_build_rain_labels.py:\n"
          f"  METEO_HOURS_BEFORE = {b}\n  RACE_HOURS = {a}\n  METEO_WET_MM = {mm}")


if __name__ == "__main__":
    main()
