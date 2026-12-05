"""
Collect OpenF1 data for every main Grand Prix race, 2023-2026:
track weather, tyre stints, race control messages, drivers per session.

Every response is saved raw, with its URL, download time and HTTP status
(raw layer of the Rain Masters pipeline).

Jupyter: paste into a cell and run (it starts automatically).
Terminal: python collect_openf1.py
"""
import json
import time
from datetime import datetime, timezone

import requests

BASE = "https://api.openf1.org/v1"
YEARS = [2023, 2024, 2025, 2026]
ENDPOINTS = ["weather", "stints", "race_control", "drivers"]
WAIT = 2.1  # seconds between requests: free tier allows 30 per minute


def get(endpoint, params):
    """One request with retry on rate limit / server errors. Returns a raw record."""
    url = f"{BASE}/{endpoint}"
    for attempt in range(5):
        r = requests.get(url, params=params, timeout=60)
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


def main(output_path="openf1_raw.json"):
    now = datetime.now(timezone.utc)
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
            print(f"  {s['location']} {s['date_start'][:10]} (session {s['session_key']})")
            for ep in ENDPOINTS:
                raw.append(get(ep, {"session_key": s["session_key"]}))

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)

    failed = [x for x in raw if x["status"] != 200]
    print(f"\nRequests: {len(raw)}, failed: {len(failed)}")
    for x in failed:
        print("  FAILED:", x["endpoint"], x["params"], x["status"])
    print(f"Saved to {output_path}")


if __name__ == "__main__":
    main()