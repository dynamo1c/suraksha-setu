"""Proof that safe routing avoids blocked roads (needs the API + GraphHopper running).

    python scripts/route_demo.py [http://localhost:8000]

1. Route from Velachery towards Guindy.
2. Block the road in the middle of that route (as an official would on the dashboard).
3. Route again: it must go around the block. Then the block is cleared again.
"""
import json
import math
import os
import sys
import urllib.error
import urllib.request

API = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
FROM, TO = (12.9791, 80.2209), (13.0067, 80.2206)     # Velachery -> Guindy
BLOCK_RADIUS_M = 40

# Official dashboard passcode (X-Official-Key); same default as the API.
OFFICIAL_KEY = os.environ.get("SURAKSHA_OFFICIAL_KEY", "suraksha2026")


def call(method, path, body=None):
    req = urllib.request.Request(API + path, method=method,
                                 headers={"Content-Type": "application/json", "X-Official-Key": OFFICIAL_KEY},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def dist_m(a, b):
    dy = (a[0] - b[0]) * 111_320
    dx = (a[1] - b[1]) * 111_320 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


def route(profile):
    q = f"/api/route?from_lat={FROM[0]}&from_lon={FROM[1]}&to_lat={TO[0]}&to_lon={TO[1]}&profile={profile}"
    return call("GET", q)


ok = True
for profile in ("foot", "car"):
    st, r1 = route(profile)
    if st != 200 or r1.get("fallback"):
        print(f"[{profile}] GraphHopper not used (status {st}, fallback={r1 and r1.get('fallback')})")
        sys.exit(1)
    pts = r1["points"]
    mid = pts[len(pts) // 2]
    print(f"[{profile}] before: {r1['distance_m']:.0f} m, {r1['time_s'] / 60:.0f} min")

    st, blk = call("POST", "/api/roads", {"lat": mid[0], "lon": mid[1], "radius_m": BLOCK_RADIUS_M,
                                          "status": "flooded", "note": "route_demo test block"})
    st, r2 = route(profile)
    through = [p for p in r2["points"] if dist_m(p, mid) < BLOCK_RADIUS_M] if st == 200 else []
    print(f"[{profile}] blocked road at {mid[0]:.5f},{mid[1]:.5f}")
    if st == 200:
        print(f"[{profile}] after:  {r2['distance_m']:.0f} m, {r2['time_s'] / 60:.0f} min, "
              f"points inside block: {len(through)}")
    passed = st == 200 and not through and r2["points"] != pts
    print(f"[{profile}] {'PASS' if passed else 'FAIL'}: route goes around the block\n")
    ok &= passed
    call("PATCH", f"/api/roads/{blk['id']}?status=cleared")

sys.exit(0 if ok else 1)
