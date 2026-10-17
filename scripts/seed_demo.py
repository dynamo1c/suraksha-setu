"""Seed the Cyclone Michaung demo: emergency zone, flood hazard zones, shelters.

    python scripts/seed_demo.py                       # API at http://localhost:8000
    python scripts/seed_demo.py --api http://192.168.1.10:8000 --declare-at 2023-12-03T12:00:00Z

Safe to re-run: the emergency, hazard zones and shelters are matched by name and
updated, never duplicated.

Everything here is DEMO data:
  * Hazard zones are ROUGH, APPROXIMATE polygons around areas reported badly flooded
    during Michaung (Dec 2023). They are not survey boundaries.
  * Shelters are made-up "DEMO" entries placed at plausible locations (schools,
    community halls, marriage halls, colleges). They are not official relief centres.

The replay clock is set to the declaration time (default 3 Dec 2023, 17:30 IST, when
the red alert for Chennai was in force) and left there for the demo.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.error
import urllib.request

# Official dashboard passcode (X-Official-Key); same default as the API.
OFFICIAL_KEY = os.environ.get("SURAKSHA_OFFICIAL_KEY", "suraksha2026")
SCENARIO = "michaung_2023"       # backend/app/core/scenarios.py
EMERGENCY_NAME = "Cyclone Michaung - Chennai (DEMO replay)"
DECLARE_AT = "2023-12-03T12:00:00Z"

# Greater Chennai plus the southern/western suburbs that flooded (lat, lon).
EMERGENCY_ZONE = [(12.80, 80.00), (12.80, 80.35), (13.26, 80.35), (13.26, 80.00)]


def blob(lat: float, lon: float, rx_km: float, ry_km: float, wobble: float = 0.15, n: int = 10):
    """Rough, irregular polygon around a centre (deterministic, so re-runs give the same shape)."""
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        k = 1 + wobble * math.sin(3 * a + lat * 7)
        pts.append((round(lat + k * ry_km / 111.32 * math.sin(a), 5),
                    round(lon + k * rx_km / (111.32 * math.cos(math.radians(lat))) * math.cos(a), 5)))
    return pts


# name, centre, east-west and north-south radius (km), severity 0..1
HAZARDS = [
    ("Velachery (approx.)", (12.977, 80.218), 1.4, 1.2, 0.90),
    ("Pallikaranai marsh & neighbourhood (approx.)", (12.940, 80.210), 1.6, 1.7, 0.90),
    ("Madipakkam (approx.)", (12.963, 80.200), 1.0, 0.9, 0.80),
    ("Mudichur (approx.)", (12.915, 80.072), 1.3, 1.1, 0.85),
    ("Tambaram - West Tambaram low areas (approx.)", (12.925, 80.110), 1.5, 1.0, 0.70),
    ("Perumbakkam (approx.)", (12.895, 80.197), 1.3, 1.1, 0.75),
    ("Manali / Ennore creek (approx.)", (13.167, 80.265), 1.6, 1.4, 0.80),
]

# name, (lat, lon), pincode, capacity
SHELTERS = [
    ("DEMO Govt Hr Sec School, Velachery North", (12.9935, 80.2175), "600042", 400),
    ("DEMO Community Hall, Adambakkam", (12.9880, 80.2040), "600088", 300),
    ("DEMO Marriage Hall, Nanganallur", (12.9790, 80.1880), "600061", 500),
    ("DEMO Corporation School, Guindy", (13.0090, 80.2130), "600032", 400),
    ("DEMO College Auditorium, Guindy", (13.0122, 80.2324), "600025", 800),
    ("DEMO Community Hall, Taramani", (12.9850, 80.2440), "600113", 300),
    ("DEMO Govt School, Thiruvanmiyur", (12.9830, 80.2600), "600041", 350),
    ("DEMO Marriage Hall, Perungudi", (12.9640, 80.2440), "600096", 450),
    ("DEMO Govt School, Thoraipakkam", (12.9400, 80.2340), "600097", 300),
    ("DEMO Community Hall, Sholinganallur", (12.9010, 80.2310), "600119", 400),
    ("DEMO Marriage Hall, Medavakkam", (12.9180, 80.1920), "600100", 500),
    ("DEMO Govt School, Keelkattalai", (12.9530, 80.1830), "600117", 300),
    ("DEMO Community Hall, Kovilambakkam", (12.9420, 80.1850), "600117", 250),
    ("DEMO Govt School, Chromepet", (12.9516, 80.1462), "600044", 500),
    ("DEMO Marriage Hall, Pallavaram", (12.9675, 80.1491), "600043", 600),
    ("DEMO Community Hall, Selaiyur", (12.9180, 80.1400), "600073", 350),
    ("DEMO Govt School, East Tambaram", (12.9250, 80.1300), "600059", 400),
    ("DEMO Marriage Hall, Perungalathur", (12.9050, 80.0950), "600063", 450),
    ("DEMO College Hall, Vandalur", (12.8920, 80.0810), "600048", 700),
    ("DEMO Govt School, Chitlapakkam", (12.9330, 80.1430), "600064", 300),
    ("DEMO Corporation School, Saidapet", (13.0280, 80.2200), "600015", 400),
    ("DEMO Community Hall, T Nagar", (13.0418, 80.2341), "600017", 500),
    ("DEMO Marriage Hall, K K Nagar", (13.0400, 80.1990), "600078", 600),
    ("DEMO Govt School, Mylapore", (13.0330, 80.2690), "600004", 400),
    ("DEMO Community Hall, Egmore", (13.0780, 80.2610), "600008", 400),
    ("DEMO Govt School, Anna Nagar", (13.0850, 80.2100), "600040", 600),
    ("DEMO Marriage Hall, Valasaravakkam", (13.0410, 80.1720), "600087", 500),
    ("DEMO Govt School, Porur", (13.0350, 80.1580), "600116", 400),
    ("DEMO Community Hall, Perambur", (13.1120, 80.2330), "600011", 450),
    ("DEMO Govt School, Kolathur", (13.1230, 80.2120), "600099", 400),
    ("DEMO Marriage Hall, Madhavaram", (13.1480, 80.2310), "600060", 500),
    ("DEMO Govt School, Kodungaiyur", (13.1370, 80.2480), "600118", 350),
    ("DEMO Community Hall, Tiruvottiyur", (13.1600, 80.3000), "600019", 400),
    ("DEMO Govt School, Manali New Town", (13.1900, 80.2665), "600103", 300),
    ("DEMO Marriage Hall, Ambattur", (13.1143, 80.1548), "600053", 600),
    ("DEMO College Auditorium, Ennore", (13.2150, 80.3200), "600057", 300),
]


def point_in_polygon(pt, poly) -> bool:
    lat, lon = pt
    inside, j = False, len(poly) - 1
    for i in range(len(poly)):
        (la_i, lo_i), (la_j, lo_j) = poly[i], poly[j]
        if (lo_i > lon) != (lo_j > lon) and lat < (la_j - la_i) * (lon - lo_i) / (lo_j - lo_i) + la_i:
            inside = not inside
        j = i
    return inside


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def raw(self, method: str, path: str, body=None):
        """Like a call, but raises urllib.error.HTTPError instead of exiting."""
        req = urllib.request.Request(self.base + path, method=method, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Official-Key": OFFICIAL_KEY})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"null")

    def __call__(self, method: str, path: str, body=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     headers={"Content-Type": "application/json", "X-Official-Key": OFFICIAL_KEY},
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
                return json.loads(data) if data else None
        except urllib.error.HTTPError as e:
            sys.exit(f"{method} {path} failed: {e.code} {e.read()[:300]!r}")
        except urllib.error.URLError as e:
            sys.exit(f"API not reachable at {self.base} ({e.reason}). Is `docker compose up` running?")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--declare-at", default=DECLARE_AT, help="replay time the emergency is declared (UTC)")
    args = ap.parse_args()
    api = Api(args.api)

    # Sanity: shelters must be inside the emergency zone and outside every flood zone.
    polys = {name: blob(c[0], c[1], rx, ry) for name, c, rx, ry, _ in HAZARDS}
    for name, loc, _, _ in SHELTERS:
        if not point_in_polygon(loc, EMERGENCY_ZONE):
            sys.exit(f"shelter outside the emergency zone: {name}")
        for hz, poly in polys.items():
            if point_in_polygon(loc, poly):
                sys.exit(f"shelter inside a flood zone: {name} in {hz}")

    api("POST", "/api/ops/clock", {"at": args.declare_at, "speed": 1})
    # Switch the command center to the Michaung scenario first, so an existing Michaung emergency
    # (and its simulated citizens) is reused instead of declaring a new one.
    try:
        api.raw("POST", "/api/scenarios/select", {"id": SCENARIO})
    except urllib.error.HTTPError as e:
        if e.code != 409:                     # 409 = not seeded yet, declared below
            raise
    active = api("GET", "/api/emergencies/active")
    if active and active["name"] == EMERGENCY_NAME:
        em_id, em_note = active["id"], "already active, kept"
    else:
        em_id = api("POST", "/api/emergencies", {"name": EMERGENCY_NAME, "kind": "cyclone", "scenario": SCENARIO,
                                                 "zone": [list(p) for p in EMERGENCY_ZONE]})["id"]
        em_note = f"declared at {args.declare_at}"
    print(f"Emergency #{em_id}: {EMERGENCY_NAME} ({em_note})")

    existing = {}
    for h in api("GET", "/api/hazards"):
        existing.setdefault(h["name"], []).append(h["id"])
    for name, _, _, _, sev in HAZARDS:
        for hid in existing.get(name, []):            # replace, so edited shapes take effect
            api("DELETE", f"/api/hazards/{hid}")
        api("POST", "/api/hazards", {"name": name, "kind": "flood", "severity": sev,
                                     "area": [list(p) for p in polys[name]], "source": "official"})
    print(f"Hazard zones: {len(HAZARDS)} (approximate polygons)")

    have = {s["name"]: s for s in api("GET", "/api/shelters")}
    created = updated = 0
    for name, (lat, lon), pin, cap in SHELTERS:
        s = have.get(name)
        if s is None:
            api("POST", "/api/shelters", {"name": name, "lat": lat, "lon": lon, "capacity": cap, "pincode": pin,
                                          "address": name.split(", ", 1)[-1] + ", Chennai " + pin})
            created += 1
        else:
            if abs(s["lat"] - lat) > 1e-5 or abs(s["lon"] - lon) > 1e-5:
                print(f"  note: {name} moved in this file but location can't be changed via the API; kept old spot")
            api("PATCH", f"/api/shelters/{s['id']}", {"capacity": cap, "status": "open"})
            updated += 1
    total = sum(c for *_, c in SHELTERS)
    print(f"Shelters: {created} created, {updated} updated, {len(SHELTERS)} total, {total:,} places")
    print(f"Replay clock left at {args.declare_at}. Change it with POST /api/ops/clock.")


if __name__ == "__main__":
    main()
