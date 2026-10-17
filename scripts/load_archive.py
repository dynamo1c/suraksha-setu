"""Load the past-disaster archive (everything except Michaung) into the API.

    python scripts/load_archive.py                    # all archive scenarios
    python scripts/load_archive.py --only dana_2024   # one scenario
    python scripts/load_archive.py --offline          # cached files only (data/raw/)

For each scenario in backend/app/core/scenarios.py (same free sources as load_michaung.py):
  * cyclone track from IBTrACS v4 (North Indian basin; IMD values where available),
  * hourly weather from the Open-Meteo archive (ECMWF IFS) on the scenario's grid,
  * daily river discharge from GloFAS (Open-Meteo Flood API); "normal" = median of the
    30 days before the event.
Flood zones and shelters come from the scenario presets (approximate, DEMO) and are
created by the API when the scenario is first selected. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
from app.core import scenarios as sc  # noqa: E402
import load_michaung as lm  # noqa: E402  (fetch, IBTrACS parsing rules, constants)

RAW = ROOT / "data" / "raw"


def fetch_json(url: str, cache: Path, refresh: bool, offline: bool):
    for attempt in range(20):
        try:
            return json.loads(lm.fetch(url, cache, refresh, offline))
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print("  rate limited by Open-Meteo; waiting 1 min")
            time.sleep(60)
    sys.exit("still rate limited; run again later (downloads so far are cached)")


def load_storm(s: sc.Scenario, refresh: bool, offline: bool):
    name, season = s.ibtracs
    lm.STORM_NAME, lm.STORM_SEASON, lm.STORM_LABEL = name, season, s.storm
    return lm.load_storm(refresh, offline)


def grid(spec: dict) -> list[tuple[float, float]]:
    def steps(a, b, d):
        out, x = [], a
        while x <= b + 1e-9:
            out.append(round(x, 3))
            x += d
        return out
    return [(la, lo) for la in steps(spec["lat0"], spec["lat1"], spec["step"]) for lo in steps(spec["lon0"], spec["lon1"], spec["step"])]


def load_weather(s: sc.Scenario, refresh: bool, offline: bool) -> list[dict]:
    pts = grid(s.grid)
    q = urllib.parse.urlencode({
        "latitude": ",".join(str(p[0]) for p in pts), "longitude": ",".join(str(p[1]) for p in pts),
        "start_date": s.start, "end_date": s.end, "hourly": ",".join(lm.HOURLY),
        "models": "ecmwf_ifs", "timezone": "GMT", "wind_speed_unit": "kmh",
    })
    data = fetch_json("https://archive-api.open-meteo.com/v1/archive?" + q, RAW / f"archive_{s.id}_weather.json", refresh, offline)
    data = data if isinstance(data, list) else [data]
    out = []
    for (la, lo), d in zip(pts, data):
        h = d["hourly"]
        obs = [{"at": t + ":00Z", "precip_mm": h["precipitation"][i], "wind_kmh": h["wind_speed_10m"][i],
                "gust_kmh": h["wind_gusts_10m"][i], "pressure_hpa": h["pressure_msl"][i],
                "humidity_pct": h["relative_humidity_2m"][i]} for i, t in enumerate(h["time"])]
        out.append({"name": f"{s.id}:{la:.2f}N {lo:.2f}E", "region": s.id, "lat": la, "lon": lo, "obs": obs})
    wettest = max(sum(o["precip_mm"] or 0 for o in p["obs"]) for p in out)
    print(f"  weather: {len(out)} points x {len(out[0]['obs'])} h, wettest point {wettest:.0f} mm over the event")
    return out


def load_rivers(s: sc.Scenario, refresh: bool, offline: bool) -> list[dict]:
    t0 = date.fromisoformat(s.start)
    base_start, base_end = (t0 - timedelta(days=30)).isoformat(), (t0 - timedelta(days=1)).isoformat()
    end = (date.fromisoformat(s.end) + timedelta(days=3)).isoformat()
    out, used = [], set()
    for name, (lat, lon), note in s.rivers:
        cands = [(round(lat + dy * lm.GLOFAS_STEP, 3), round(lon + dx * lm.GLOFAS_STEP, 3))
                 for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
        q = urllib.parse.urlencode({
            "latitude": ",".join(str(c[0]) for c in cands), "longitude": ",".join(str(c[1]) for c in cands),
            "daily": "river_discharge", "start_date": base_start, "end_date": end,
        })
        slug = "".join(ch for ch in name.lower() if ch.isalnum())[:24]
        data = fetch_json("https://flood-api.open-meteo.com/v1/flood?" + q, RAW / f"archive_{s.id}_river_{slug}.json", refresh, offline)
        cells = []
        for d in data:
            key = (round(d["latitude"], 3), round(d["longitude"], 3))
            times, qs = d["daily"]["time"], d["daily"]["river_discharge"]
            normal = lm._median([v for t, v in zip(times, qs) if t <= base_end])
            cells.append({"key": key, "lat": key[0], "lon": key[1], "normal": normal, "times": times, "q": qs,
                          "peak": max((v or 0) for v in qs)})
        free = [c for c in cells if c["key"] not in used and c["normal"] >= lm.MIN_CHANNEL_M3S]
        if not free:
            print(f"  river {name}: no river channel nearby, skipped")
            continue
        own = min(free, key=lambda c: abs(c["lat"] - lat) + abs(c["lon"] - lon))
        best = max(free, key=lambda c: c["peak"])
        cell = own if own["peak"] >= 0.25 * best["peak"] else best      # the main channel, not a side cell
        used.add(cell["key"])
        print(f"  river {name}: cell {cell['lat']},{cell['lon']}, normal {cell['normal']:.1f} m3/s, "
              f"peak {cell['peak']:.0f} m3/s ({cell['peak'] / cell['normal']:.1f}x)")
        out.append({"name": name, "region": s.id, "lat": cell["lat"], "lon": cell["lon"], "normal_m3s": round(cell["normal"], 2),
                    "note": note, "obs": [{"at": t + "T00:00:00Z", "discharge_m3s": v} for t, v in zip(cell["times"], cell["q"])]})
    return out


def post(api: str, body: dict):
    req = urllib.request.Request(api.rstrip("/") + "/api/data/import", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Official-Key": lm.OFFICIAL_KEY})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"import failed: {e.code} {e.read()[:500]!r}")
    except urllib.error.URLError as e:
        sys.exit(f"API not reachable at {api} ({e.reason}). Is `docker compose up` running?")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--only", choices=[s.id for s in sc.ARCHIVE if s.id != "michaung_2023"])
    ap.add_argument("--refresh", action="store_true", help="re-download even if cached")
    ap.add_argument("--offline", action="store_true", help="never download; fail if a cache file is missing")
    args = ap.parse_args()
    for s in sc.ARCHIVE:
        if s.id == "michaung_2023" or (args.only and s.id != args.only):
            continue
        print(f"{s.name} ({s.when})")
        storms = [load_storm(s, args.refresh, args.offline)] if s.ibtracs else []
        body = {"storms": storms, "weather": load_weather(s, args.refresh, args.offline),
                "rivers": load_rivers(s, args.refresh, args.offline)}
        print("  imported:", post(args.api, body))


if __name__ == "__main__":
    main()
