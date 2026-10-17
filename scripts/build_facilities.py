"""Build the shelter + hospital directory from OpenStreetMap and load it into the API.

    python scripts/build_facilities.py                         # every *.osm.pbf region file in data/osm (not the merged one)
    python scripts/build_facilities.py --files odisha.osm.pbf  # just one region

What is kept (osmium, run in a throwaway debian container):
  * hospitals and clinics (beds from the `beds` tag when mapped);
  * candidate shelters: schools, colleges / universities, community centres and town halls,
    marriage / event halls, large places of worship (mapped as a building or site >= 300 m2),
    cyclone / flood / relief shelters (amenity=shelter with such a name, or any feature whose
    name says "cyclone shelter" etc.).
Capacity of a candidate shelter (labelled with how it was estimated):
  * building footprint: area x floors x 0.75 usable / 3.5 m2 per person (Sphere minimum), at most 3,000;
  * site outline only: 10 % of the site assumed built-up, same rule, at most 1,500;
  * point only: a typical number for that kind of building.
These are estimates for planning, to be confirmed by the shelter in-charge.
Standard library only (plus Docker for osmium).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OSM = ROOT / "data" / "osm"
OUT = ROOT / "data" / "facilities"
KEY = os.environ.get("SURAKSHA_OFFICIAL_KEY", "suraksha2026")
SKIP = {"chennai.osm.pbf", "india-ops.osm.pbf"}
STATE_OF_FILE = {"odisha.osm.pbf": "Odisha", "assam.osm.pbf": "Assam"}

FILTER = ("nwr/amenity=hospital,clinic,school,college,university,community_centre,events_venue,marriage_hall,townhall,"
          "shelter,place_of_worship,social_facility nwr/building=school,hospital,college,university")
M2_PER_PERSON = 3.5
USABLE = 0.75
SITE_BUILT = 0.10            # campuses are mostly open ground
MAX_SITE = 1500              # a site outline alone never claims more than this
MAX_BUILDING = 3000
TYPICAL = {"school": 250, "college": 400, "community_hall": 150, "marriage_hall": 300, "worship": 150,
           "cyclone_shelter": 500, "relief_centre": 300, "other": 150}
SHELTER_NAME = re.compile(r"cyclone|flood|relief|rehabilitation|multi ?purpose|\bmcs\b|\bmpcs\b|shelter home|evacuation", re.I)


def osmium(pbf: Path) -> Path:
    """Filter + export one region file to GeoJSON sequence (cached next to the output)."""
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / (pbf.stem.replace(".osm", "") + ".geojsonseq")
    if out.exists() and out.stat().st_mtime > pbf.stat().st_mtime:
        return out
    cmd = ["docker", "run", "--rm", "-v", f"{OSM}:/in:ro", "-v", f"{OUT}:/out", "debian:bookworm-slim", "sh", "-c",
           "apt-get update -qq >/dev/null && apt-get install -y -qq osmium-tool >/dev/null 2>&1 && "
           f"osmium tags-filter /in/{pbf.name} {FILTER} -o /tmp/f.pbf --overwrite && "
           f"osmium export /tmp/f.pbf -f geojsonseq -x print_record_separator=false --geometry-types=point,polygon "
           f"-a type,id -o /out/{out.name} --overwrite"]
    print(f"  osmium on {pbf.name} ...")
    subprocess.run(cmd, check=True, env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    return out


def ring_area_centroid(ring):
    """(area m2, (lat, lon)) of a lon/lat ring, in a local flat projection."""
    lat0 = sum(p[1] for p in ring) / len(ring)
    kx, ky = 111_320 * math.cos(math.radians(lat0)), 111_320
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        X1, Y1, X2, Y2 = x1 * kx, y1 * ky, x2 * kx, y2 * ky
        c = X1 * Y2 - X2 * Y1
        a += c
        cx += (X1 + X2) * c
        cy += (Y1 + Y2) * c
    if abs(a) < 1e-9:
        return 0.0, (ring[0][1], ring[0][0])
    return abs(a) / 2, (cy / (3 * a) / ky, cx / (3 * a) / kx)


def geometry(g):
    if g["type"] == "Point":
        return 0.0, (g["coordinates"][1], g["coordinates"][0])
    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
    best = max((ring_area_centroid(p[0]) for p in polys), key=lambda x: x[0])
    area = sum(ring_area_centroid(p[0])[0] for p in polys)
    return area, best[1]


def kind_of(t: dict) -> str | None:
    name = t.get("name", "") + " " + t.get("name:en", "")
    a, b = t.get("amenity", ""), t.get("building", "")
    if SHELTER_NAME.search(name) and (a in ("shelter", "social_facility", "community_centre", "townhall", "") or "shelter" in name.lower()):
        return "cyclone_shelter"
    if a == "hospital" or b == "hospital":
        return "hospital"
    if a == "clinic":
        return "clinic"
    if a == "school" or b == "school":
        return "school"
    if a in ("college", "university") or b in ("college", "university"):
        return "college"
    if a in ("community_centre", "townhall") or (a == "social_facility" and t.get("social_facility") == "shelter"):
        return "community_hall"
    if a in ("events_venue", "marriage_hall"):
        return "marriage_hall"
    if a == "place_of_worship":
        return "worship"
    return None


def to_int(v):
    m = re.match(r"\s*(\d+)", str(v or ""))
    return int(m.group(1)) if m else None


def facility(feat: dict, state: str | None) -> dict | None:
    t = feat.get("properties", {})
    k = kind_of(t)
    if k is None:
        return None
    area, (lat, lon) = geometry(feat["geometry"])
    if k == "worship" and area < 300:
        return None                                    # small shrines are not shelters
    levels = to_int(t.get("building:levels")) or 1
    cap, basis = None, ""
    if k in ("hospital", "clinic"):
        cap = to_int(t.get("beds"))
        basis = "beds (OpenStreetMap)" if cap else ""
    elif area >= 40 and t.get("building") not in (None, "", "no"):
        cap = min(int(area * levels * USABLE / M2_PER_PERSON), MAX_BUILDING)
        basis = f"floor area {area:.0f} m2 x {levels} floor(s), 3.5 m2/person"
    elif area >= 200:
        cap = min(int(area * SITE_BUILT * USABLE / M2_PER_PERSON), MAX_SITE)
        basis = f"site {area:.0f} m2, ~10% built-up, 3.5 m2/person"
    else:
        cap, basis = TYPICAL.get(k), f"typical {k.replace('_', ' ')} (no footprint mapped)"
    if cap is not None and k not in ("hospital", "clinic"):
        cap = max(20, cap)
    addr = t.get("addr:full") or ", ".join(x for x in (t.get("addr:housenumber"), t.get("addr:street"),
                                                       t.get("addr:city") or t.get("addr:place")) if x)
    pin = re.sub(r"\D", "", t.get("addr:postcode", ""))
    otype = {"node": "n", "way": "w", "relation": "r"}.get(t.get("@type"), "x")
    return {"source": "osm", "source_ref": f"osm:{otype}{t.get('@id')}", "name": (t.get("name:en") or t.get("name") or "")[:160],
            "kind": k, "lat": round(lat, 6), "lon": round(lon, 6), "area_m2": round(area, 1) if area else None,
            "levels": levels if area else None, "capacity": cap, "capacity_basis": basis[:80], "designated": False,
            "address": addr[:200], "district": (t.get("addr:district") or None) and t["addr:district"][:60],
            "state": (t.get("addr:state") or state or None) and (t.get("addr:state") or state)[:40],
            "pincode": pin if len(pin) == 6 else None, "phone": (t.get("phone") or t.get("contact:phone") or None) and
            (t.get("phone") or t.get("contact:phone"))[:30], "emergency": (t.get("emergency") == "yes") if k == "hospital" else None}


def post(api: str, rows: list[dict]):
    req = urllib.request.Request(api.rstrip("/") + "/api/facilities/import", data=json.dumps({"facilities": rows}).encode(),
                                 method="POST", headers={"Content-Type": "application/json", "X-Official-Key": KEY})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"import failed: {e.code} {e.read()[:400]!r}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--files", nargs="*")
    args = ap.parse_args()
    files = [OSM / f for f in args.files] if args.files else sorted(p for p in OSM.glob("*.osm.pbf") if p.name not in SKIP)
    for pbf in files:
        seq = osmium(pbf)
        rows, kinds = [], {}
        with open(seq, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip().lstrip("\x1e")
                if not line:
                    continue
                f = facility(json.loads(line), STATE_OF_FILE.get(pbf.name))
                if f:
                    rows.append(f)
                    kinds[f["kind"]] = kinds.get(f["kind"], 0) + 1
        rows = list({r["source_ref"]: r for r in rows}.values())
        print(f"  {pbf.name}: {len(rows)} facilities {dict(sorted(kinds.items(), key=lambda x: -x[1]))}")
        for i in range(0, len(rows), 2000):
            post(args.api, rows[i:i + 2000])
        print(f"  {pbf.name}: imported")


if __name__ == "__main__":
    main()
