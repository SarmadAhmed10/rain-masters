"""
Collect OpenF1 data for every main Grand Prix race, 2023-2026:
track weather, tyre stints, race control messages, drivers per session.

Every response is saved raw, with its URL, download time and HTTP status
(raw layer of the Rain Masters pipeline).

Output: data/raw/openf1_raw.json

Network errors (timeout, connection reset) are retried like 429/5xx.
Progress is saved after every race, and a new run keeps every race already
downloaded with status 200, so a crash or Ctrl+C loses at most one race.

Run: docker compose run --rm app python 05_openf1_collect.py
"""
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE = "https://api.openf1.org/v1"
YEARS = [2023, 2024, 2025, 2026]
ENDPOINTS = ["weather", "stints", "race_control", "drivers"]
OUTPUT = Path("data/raw/openf1_raw.json")
WAIT = 2.1  # seconds between requests: free tier allows 30 per minute


def get(endpoint, params):
    """One request with retry on rate limit / server errors. Returns a raw record."""
    url = f"{BASE}/{endpoint}"
    for attempt in range(5):
        try:
            r = requests.get(url, params=params, timeout=60)
        except requests.RequestException as error:
            print(f"  network error on {endpoint} {params} ({error}), retrying in 30 s")
            time.sleep(30)
            continue
        time.sleep(WAIT)
        if r.status_code == 429 or r.status_code >= 500:
            print(f"  {r.status_code} on {endpoint} {params}, retrying in 30 s")
            time.sleep(30)
            continue
        return {
            "endpoint": endpoint,
            "url": r.url,
            "params": params,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "status": r.status_code,
            "data": r.json() if r.status_code == 200 else None,
        }
    return {
        "endpoint": endpoint,
        "url": url,
        "params": params,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "status": "failed_after_retries",
        "data": None,
    }


def save(raw, output_path):
    """Temporary file first, then replace, so a crash never leaves half a file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(output_path)


def load_done(output_path):
    """Races already complete in an earlier run: {session_key: [its 4 records]}."""
    if not output_path.exists():
        return {}
    by_session = {}
    for rec in json.loads(output_path.read_text(encoding="utf-8")):
        if rec["endpoint"] != "sessions":
            by_session.setdefault(rec["params"]["session_key"], []).append(rec)
    return {k: v for k, v in by_session.items()
            if len(v) == len(ENDPOINTS) and all(x["status"] == 200 for x in v)}


def with_done(raw, done):
    """raw plus the finished races from earlier runs that raw does not hold yet."""
    have = {x["params"].get("session_key") for x in raw}
    return raw + [r for k, v in done.items() if k not in have for r in v]


def main(output_path=OUTPUT):
    output_path = Path(output_path)
    now = datetime.now(timezone.utc)
    done = load_done(output_path)
    print(f"Races already downloaded: {len(done)}")
    raw = []

    for year in YEARS:
        sess = get("sessions", {"year": year, "session_name": "Race"})
        raw.append(sess)
        sessions = sess["data"] or []
        print(f"{year}: {len(sessions)} race sessions")

        for s in sessions:
            if s.get("is_cancelled"):
                print(f"  skip {s['location']} ({s['date_start'][:10]}): cancelled")
                continue
            start = datetime.fromisoformat(s["date_start"])
            if start > now:
                print(f"  skip {s['location']} ({s['date_start'][:10]}): not raced yet")
                continue
            if s["session_key"] in done:
                raw.extend(done[s["session_key"]])
                continue
            print(f"  {s['location']} {s['date_start'][:10]} (session {s['session_key']})")
            for ep in ENDPOINTS:
                raw.append(get(ep, {"session_key": s["session_key"]}))
            save(with_done(raw, done), output_path)

    raw = with_done(raw, done)   # keep finished races even if a sessions request failed
    save(raw, output_path)

    failed = [x for x in raw if x["status"] != 200]
    print(f"\nRecords: {len(raw)} (races reused from earlier runs: "
          f"{sum(k in done for k in {x['params'].get('session_key') for x in raw})}), failed: {len(failed)}")
    for x in failed:
        print("  FAILED:", x["endpoint"], x["params"], x["status"])
    print(f"Saved to {output_path}")


if __name__ == "__main__":
    main()
