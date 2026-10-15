"""Load Cyclone Michaung (Chennai, Dec 2023) data into the API for the demo replay.

    python scripts/load_michaung.py                 # API at http://localhost:8000
    python scripts/load_michaung.py --api http://192.168.1.10:8000
    python scripts/load_michaung.py --refresh       # re-download instead of using the cache

Sources (all free, no API key; cached in data/raw/ so the demo never needs internet):
  * Cyclone track: IBTrACS v4, North Indian basin (NOAA NCEI). IMD New Delhi values
    (3-min wind, grade) where available, JTWC otherwise.
  * Weather: Open-Meteo historical archive, ECMWF IFS 9 km model, hourly, 1-7 Dec 2023,
    on a 0.1 degree grid over Chennai (12.75-13.25 N, 79.95-80.35 E).
  * Rivers: Open-Meteo Flood API (GloFAS v4, ~5 km grid), daily discharge 1 Nov-10 Dec 2023.
    November's median is the "normal" flow. GloFAS can put a river in a neighbouring cell,
    so for each river we try the 3x3 cells around it (see pick_river_cell).

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"

STORM_NAME, STORM_SEASON = "MICHAUNG", "2023"
STORM_LABEL = "MICHAUNG 2023"
IBTRACS_URL = ("https://www.ncei.noaa.gov/data/international-best-track-archive-for-climate-stewardship-ibtracs/"
               "v04r01/access/csv/ibtracs.NI.list.v04r01.csv")

WEATHER_START, WEATHER_END = "2023-12-01", "2023-12-07"
GRID_LATS = [round(12.75 + 0.1 * i, 2) for i in range(6)]       # 12.75 .. 13.25
GRID_LONS = [round(79.95 + 0.1 * i, 2) for i in range(5)]       # 79.95 .. 80.35
HOURLY = ["precipitation", "wind_speed_10m", "wind_gusts_10m", "pressure_msl", "relative_humidity_2m"]

RIVER_START, RIVER_END = "2023-11-01", "2023-12-10"
BASELINE_END = "2023-11-30"           # November = normal flow before the storm
GLOFAS_STEP = 0.05                    # GloFAS grid spacing (degrees)
MIN_CHANNEL_M3S = 1.0                 # median below this = no real river channel in that cell
# Official dashboard passcode (X-Official-Key); same default as the API.
OFFICIAL_KEY = os.environ.get("SURAKSHA_OFFICIAL_KEY", "suraksha2026")

RIVERS = [
    # name, (lat, lon) of a point on the river, note shown on the dashboard
    ("Adyar (Saidapet)", (13.020, 80.225), "Adyar river near Saidapet"),
    ("Cooum (Chetpet)", (13.073, 80.240), "Cooum river near Chetpet"),
    ("Kosasthalaiyar (Ennore)", (13.225, 80.280), "Kosasthalaiyar near Ennore creek / Manali"),
    ("Pallikaranai marsh inflow", (12.935, 80.215),
     "The marsh itself has no GloFAS channel; this is the catchment draining into it "
     "(Medavakkam / Selaiyur side)"),
]


# ---------- download with cache ----------

def fetch(url: str, cache: Path, refresh: bool, offline: bool) -> bytes:
    if cache.exists() and not refresh:
        return cache.read_bytes()
    if offline:
        sys.exit(f"missing cached file {cache} and --offline was given")
    print(f"  downloading {url[:100]}{'...' if len(url) > 100 else ''}")
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(data)
    return data


def num(s: str):
    s = (s or "").strip()
    return float(s) if s else None


# ---------- cyclone track ----------

def load_storm(refresh: bool, offline: bool) -> dict:
    raw = fetch(IBTRACS_URL, RAW / "ibtracs.NI.list.v04r01.csv", refresh, offline).decode("utf-8", "replace")
    points = []
    for r in csv.DictReader(raw.splitlines()):
        if r["NAME"] != STORM_NAME or r["SEASON"] != STORM_SEASON:
            continue
        nd = num(r["NEWDELHI_WIND"]) is not None
        points.append({
            "at": r["ISO_TIME"].replace(" ", "T") + "Z",
            "lat": num(r["NEWDELHI_LAT"]) if nd and num(r["NEWDELHI_LAT"]) is not None else num(r["LAT"]),
            "lon": num(r["NEWDELHI_LON"]) if nd and num(r["NEWDELHI_LON"]) is not None else num(r["LON"]),
            "wind_kt": num(r["NEWDELHI_WIND"]) if nd else num(r["USA_WIND"]),
            "pressure_hpa": num(r["NEWDELHI_PRES"]) if nd else num(r["USA_PRES"]),
            "grade": r["NEWDELHI_GRADE"].strip() if nd else "",
            "agency": "newdelhi" if nd else "jtwc",
            "dist_to_land_km": num(r["DIST2LAND"]),
        })
    if not points:
        sys.exit("Michaung not found in IBTrACS file")
    peak = max(points, key=lambda p: p["wind_kt"] or 0)
    print(f"  track: {len(points)} points {points[0]['at']} .. {points[-1]['at']}, "
          f"peak {peak['wind_kt']:.0f} kt {peak['grade']} at {peak['at']}")
    return {"name": STORM_LABEL, "points": points}


# ---------- weather ----------

def load_weather(refresh: bool, offline: bool) -> list[dict]:
    lats = [la for la in GRID_LATS for _ in GRID_LONS]
    lons = [lo for _ in GRID_LATS for lo in GRID_LONS]
    q = urllib.parse.urlencode({
        "latitude": ",".join(map(str, lats)), "longitude": ",".join(map(str, lons)),
        "start_date": WEATHER_START, "end_date": WEATHER_END, "hourly": ",".join(HOURLY),
        "models": "ecmwf_ifs", "timezone": "GMT", "wind_speed_unit": "kmh",
    })
    data = json.loads(fetch("https://archive-api.open-meteo.com/v1/archive?" + q,
                            RAW / "openmeteo_archive_michaung.json", refresh, offline))
    out = []
    for la, lo, d in zip(lats, lons, data):
        h = d["hourly"]
        obs = [{"at": t + ":00Z", "precip_mm": h["precipitation"][i], "wind_kmh": h["wind_speed_10m"][i],
                "gust_kmh": h["wind_gusts_10m"][i], "pressure_hpa": h["pressure_msl"][i],
                "humidity_pct": h["relative_humidity_2m"][i]} for i, t in enumerate(h["time"])]
        out.append({"name": f"{la:.2f}N {lo:.2f}E", "lat": la, "lon": lo, "obs": obs})
    total = max(sum(o["precip_mm"] or 0 for o in p["obs"]) for p in out)
    print(f"  weather: {len(out)} grid points x {len(out[0]['obs'])} hours, wettest point {total:.0f} mm in 7 days")
    return out


# ---------- rivers ----------

def _median(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[len(xs) // 2] if xs else 0.0


def pick_river_cell(point, candidates, used):
    """The GloFAS cell containing the river if it has a real channel; otherwise the
    nearest neighbouring cell that has one and is not already used by another river.
    Returns (cell, reason)."""
    lat, lon = point
    dist = lambda c: math.hypot(c["lat"] - lat, (c["lon"] - lon) * math.cos(math.radians(lat)))  # noqa: E731
    own = min(candidates, key=dist)
    if own["normal"] >= MIN_CHANNEL_M3S and own["key"] not in used:
        return own, "own cell"
    options = [c for c in candidates if c["normal"] >= MIN_CHANNEL_M3S and c["key"] not in used]
    if not options:
        return None, "no river channel nearby"
    best = min(options, key=lambda c: (dist(c), -c["normal"]))
    return best, f"nearest cell with a channel, {dist(best) * 111:.1f} km away (own cell has none)"


def load_rivers(refresh: bool, offline: bool) -> list[dict]:
    out, used = [], set()
    for name, (lat, lon), note in RIVERS:
        cands = [(round(lat + dy * GLOFAS_STEP, 3), round(lon + dx * GLOFAS_STEP, 3))
                 for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
        q = urllib.parse.urlencode({
            "latitude": ",".join(str(c[0]) for c in cands), "longitude": ",".join(str(c[1]) for c in cands),
            "daily": "river_discharge", "start_date": RIVER_START, "end_date": RIVER_END,
        })
        slug = name.split(" ")[0].lower()
        data = json.loads(fetch("https://flood-api.open-meteo.com/v1/flood?" + q,
                                RAW / f"glofas_{slug}.json", refresh, offline))
        cells = {}
        for d in data:
            key = (round(d["latitude"], 3), round(d["longitude"], 3))
            times, q_ = d["daily"]["time"], d["daily"]["river_discharge"]
            normal = _median([v for t, v in zip(times, q_) if t <= BASELINE_END])
            cells[key] = {"key": key, "lat": key[0], "lon": key[1], "normal": normal, "times": times, "q": q_}
        cell, why = pick_river_cell((lat, lon), list(cells.values()), used)
        if cell is None:
            print(f"  river {name}: {why}, skipped")
            continue
        used.add(cell["key"])
        peak = max((v or 0) for v in cell["q"])
        print(f"  river {name}: cell {cell['lat']},{cell['lon']} ({why}), normal {cell['normal']:.1f} m3/s, "
              f"peak {peak:.0f} m3/s ({peak / cell['normal']:.0f}x)")
        out.append({"name": name, "lat": cell["lat"], "lon": cell["lon"], "normal_m3s": round(cell["normal"], 2),
                    "note": note, "obs": [{"at": t + "T00:00:00Z", "discharge_m3s": v}
                                          for t, v in zip(cell["times"], cell["q"])]})
    return out


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--refresh", action="store_true", help="re-download even if cached")
    ap.add_argument("--offline", action="store_true", help="never download; fail if a cache file is missing")
    args = ap.parse_args()
    if args.refresh and args.offline:
        sys.exit("--refresh and --offline cannot be combined")

    print("Cyclone track (IBTrACS)")
    storm = load_storm(args.refresh, args.offline)
    print("Weather (Open-Meteo archive)")
    weather = load_weather(args.refresh, args.offline)
    print("Rivers (Open-Meteo Flood / GloFAS)")
    rivers = load_rivers(args.refresh, args.offline)

    body = json.dumps({"storms": [storm], "weather": weather, "rivers": rivers}).encode()
    req = urllib.request.Request(args.api.rstrip("/") + "/api/data/import", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "X-Official-Key": OFFICIAL_KEY})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            print("Imported:", json.loads(r.read()))
    except urllib.error.HTTPError as e:
        sys.exit(f"import failed: {e.code} {e.read()[:500]!r}")
    except urllib.error.URLError as e:
        sys.exit(f"API not reachable at {args.api} ({e.reason}). Is `docker compose up` running?")


if __name__ == "__main__":
    main()
