"""Pick the GloFAS cell for every All-India gauge and derive its flood thresholds.

    python scripts/build_gauges.py            # writes backend/app/data/gauges.json

For each gauge in backend/app/core/hydro.py:
  1. look at the 3x3 GloFAS cells (0.05 degree) around the river point for 2024 and keep the
     one with the largest median flow (the main channel, not a side cell);
  2. download that cell's daily discharge for 2023-2024 and store the percentiles that
     hydro.thresholds_from() turns into normal / warning / danger / extreme levels.

Run once (about 6,000 Open-Meteo API units; it waits out 429 rate limits); the result is committed so the API never
needs this step. Standard library only; raw downloads are cached in data/raw/.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from app.core import hydro  # noqa: E402

RAW = ROOT / "data" / "raw"
OUT = ROOT / "backend" / "app" / "data" / "gauges.json"
STEP = 0.05
URL = "https://flood-api.open-meteo.com/v1/flood?"


def get(params: dict, cache: Path):
    if cache.exists():
        return json.loads(cache.read_bytes())
    url = URL + urllib.parse.urlencode(params)
    print(f"  downloading {url[:110]}...")
    for attempt in range(30):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                data = r.read()
            break
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print("  rate limited by Open-Meteo; waiting 2 min")
            time.sleep(120)
    else:
        sys.exit("still rate limited after an hour; run again later (downloads so far are cached)")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(data)
    return json.loads(data)


def main():
    chosen = {}
    for g in hydro.GAUGES:
        cells = [(round(g.lat + dy * STEP, 3), round(g.lon + dx * STEP, 3)) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
        data = get({"latitude": ",".join(str(c[0]) for c in cells), "longitude": ",".join(str(c[1]) for c in cells),
                    "daily": "river_discharge", "start_date": "2024-01-01", "end_date": "2024-12-31"},
                   RAW / f"gauge_scan_{g.id}.json")
        med = lambda d: hydro.percentile(d["daily"]["river_discharge"], 50)  # noqa: E731
        key = lambda d: (round(d["latitude"], 3), round(d["longitude"], 3))  # noqa: E731
        free = [d for d in data if key(d) not in chosen.values()]
        best = max(free, key=med)
        own = min(free, key=lambda d: abs(d["latitude"] - g.lat) + abs(d["longitude"] - g.lon))
        # The river's own cell, unless a neighbour carries far more water (the real channel).
        if med(own) >= 0.25 * med(best):
            best = own
        chosen[g.id] = key(best)
        print(f"{g.id:24} cell {chosen[g.id]} median 2024 {hydro.percentile(best['daily']['river_discharge'], 50):.1f} m3/s")

    out = {}
    for gid, (la, lo) in chosen.items():
        d = get({"latitude": la, "longitude": lo, "daily": "river_discharge",
                 "start_date": "2023-01-01", "end_date": "2024-12-31"}, RAW / f"gauge_history_{gid}_{la}_{lo}.json")
        q = d["daily"]["river_discharge"]
        th = hydro.thresholds_from(q)
        out[gid] = {"cell_lat": chosen[gid][0], "cell_lon": chosen[gid][1], "years": "2023-2024",
                    "normal": th.normal, "warning": th.warning, "danger": th.danger, "extreme": th.extreme,
                    "record_max": round(max(v for v in q if v is not None), 1)}
        print(f"{gid:24} normal {th.normal:9.1f}  warning {th.warning:9.1f}  danger {th.danger:9.1f}  "
              f"extreme {th.extreme:9.1f}  max {out[gid]['record_max']:9.1f}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
