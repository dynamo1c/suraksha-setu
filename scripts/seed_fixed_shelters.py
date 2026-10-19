"""Seed a city's FIXED official shelter list from the facility directory (DEMO data).

    python scripts/seed_fixed_shelters.py                    # Bangalore, 4 x 4 grid, API at localhost:8000
    python scripts/seed_fixed_shelters.py --city bangalore --grid 5

In real use an official list (district disaster plan) is imported or entered by officials. For the
demo, the city's bounding box is cut into a grid and the biggest school, college or community hall
of each cell (from OpenStreetMap, capacity estimated from floor area) becomes an official shelter:
put on the facility directory's official list and created as a shelter in STANDBY. When an
emergency is declared there, the dashboard's shelter step lists them with a switch each and an
"Open all official shelters" button.

Safe to re-run: a facility that already has a shelter is skipped.
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request

CITIES = {
    # west, south, east, north
    "bangalore": (77.46, 12.84, 77.76, 13.10),
}
KINDS = "school,college,community_hall"
MIN_CAPACITY = 250
# A shelter people can find: a named school / college / hall, not a campus sub-block or a hospital wing.
WANT = ("school", "vidyalaya", "college", "hall", "kalyana", "bhavan", "mandapa", "community", "auditorium")
AVOID = ("hospital", "dental", "medical", "block", "building", "hostel", "lab", "research", "cell", "clinic")


def good_name(name) -> bool:
    n = (name or "").lower()
    return len(n) >= 10 and any(w in n for w in WANT) and not any(x in n for x in AVOID)


def score(f) -> float:
    # schools and halls first (that is where Indian relief camps actually go), then size, then a known address
    return min(f["capacity"], 1500) + (600 if f["kind"] in ("school", "community_hall") else 0) + (200 if f.get("address") else 0)


def call(api: str, method: str, path: str, body=None):
    headers = {"X-Official-Key": os.environ.get("SURAKSHA_OFFICIAL_KEY", "suraksha2026")}
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    req = urllib.request.Request(api + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"null")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--city", default="bangalore", choices=sorted(CITIES))
    ap.add_argument("--grid", type=int, default=4)
    a = ap.parse_args()
    w, s, e, n = CITIES[a.city]
    have = {x.get("facility_id") for x in call(a.api, "GET", "/api/shelters")}
    made = skipped = 0
    for i in range(a.grid):
        for j in range(a.grid):
            cw, ce = w + (e - w) * i / a.grid, w + (e - w) * (i + 1) / a.grid
            cs, cn = s + (n - s) * j / a.grid, s + (n - s) * (j + 1) / a.grid
            res = call(a.api, "GET", f"/api/facilities?bbox={cw},{cs},{ce},{cn}&kinds={KINDS}&limit=200")
            best = [f for f in res["facilities"] if good_name(f.get("name")) and (f.get("capacity") or 0) >= MIN_CAPACITY]
            if not best:
                continue
            f = max(best, key=score)
            if f["id"] in have:
                skipped += 1
                continue
            call(a.api, "PATCH", f"/api/facilities/{f['id']}", {"designated": True})
            call(a.api, "POST", "/api/shelters", {
                "name": f["name"][:120], "lat": f["lat"], "lon": f["lon"], "capacity": int(min(f["capacity"], 1500)),
                "address": (f.get("address") or "")[:200], "pincode": f.get("pincode"),
                "kind": "official", "status": "standby", "facility_id": f["id"]})
            made += 1
            print(f"  official shelter: {f['name']} ({f['kind']}, {f['capacity']} people)")
    print(f"{a.city}: {made} official shelters created in standby, {skipped} already there")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.URLError as e:
        raise SystemExit(f"API not reachable: {e}")
