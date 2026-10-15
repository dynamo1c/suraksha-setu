"""Simulated citizens for the Michaung demo (early version of the ~2,000-person simulator).

    python scripts/simulate.py                    # 200 people
    python scripts/simulate.py --people 2000
    python scripts/simulate.py --api http://192.168.1.10:8000 --seed 7

Run after scripts/seed_demo.py. Re-running with the same --seed reuses the same
people (phone numbers are derived from the seed), so nobody is duplicated.

Story (replay clock, IST):
  3 Dec 17:30  emergency declared, everyone's phone reports where they are
  3 Dec 18:00  shelters allocated
  3 Dec 18:00-23:00  evacuees walk to their shelter and get auto-checked-in;
               people at home keep pinging; some phones in flood zones go silent;
               a few press SOS, some mark themselves safe, feature phones text HELP
  4 Dec 08:30  replay clock is left here and the stranded detector runs
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

sys.path.insert(0, __file__.rsplit("scripts", 1)[0] + "scripts")
from seed_demo import HAZARDS, blob, point_in_polygon  # noqa: E402

T0 = datetime(2023, 12, 3, 12, 0, tzinfo=timezone.utc)          # 17:30 IST, declaration
END = datetime(2023, 12, 4, 3, 0, tzinfo=timezone.utc)          # 08:30 IST next morning
SMS_SECRET = "change-me"

# Where people live: mostly the flood-prone areas, some elsewhere in the city.
HOME_AREAS = [(name, c, rx, ry) for name, c, rx, ry, _ in HAZARDS]
CITY = ((12.88, 13.15), (80.10, 80.28))
# Official dashboard passcode (X-Official-Key); same default as the API.
OFFICIAL_KEY = os.environ.get("SURAKSHA_OFFICIAL_KEY", "suraksha2026")
PINCODES = {"Velachery": "600042", "Pallikaranai": "600100", "Madipakkam": "600091", "Mudichur": "600048",
            "Tambaram": "600045", "Perumbakkam": "600100", "Manali": "600068"}


class Api:
    def __init__(self, base):
        self.base = base.rstrip("/")

    def __call__(self, method, path, body=None, token=None, ok=(200,)):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=json.dumps(body, default=str).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "X-Official-Key": OFFICIAL_KEY,
                                              **({"X-Citizen-Token": token} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
                return json.loads(data) if data else None
        except urllib.error.HTTPError as e:
            if e.code in ok:
                return None
            raise RuntimeError(f"{method} {path} -> {e.code}: {e.read()[:200]!r}")


def jitter(rng, lat, lon, metres):
    d = rng.uniform(0, metres)
    a = rng.uniform(0, 2 * math.pi)
    return (lat + d * math.sin(a) / 111_320, lon + d * math.cos(a) / (111_320 * math.cos(math.radians(lat))))


def home_for(rng):
    if rng.random() < 0.8:
        name, (lat, lon), rx, ry = rng.choice(HOME_AREAS)
        poly = blob(lat, lon, rx, ry)
        for _ in range(50):
            p = jitter(rng, lat, lon, max(rx, ry) * 1000)
            if point_in_polygon(p, poly):
                return p, PINCODES.get(name.split(" ")[0], "600042"), True
    return (rng.uniform(*CITY[0]), rng.uniform(*CITY[1])), "600017", False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--people", type=int, default=200)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    api, rng = Api(args.api), random.Random(args.seed)

    if not api("GET", "/api/emergencies/active"):
        sys.exit("No active emergency. Run scripts/seed_demo.py first.")
    api("POST", "/api/ops/clock", {"at": T0.isoformat(), "speed": 1})

    # ---- households: families of 2-5 share a group code; ~35% live alone ----
    households, n = [], 0
    while n < args.people:
        size = 1 if rng.random() < 0.35 else min(rng.randint(2, 5), args.people - n)
        home, pin, flood = home_for(rng)
        r = rng.random()
        fate = ("evacuate" if r < 0.45 else "home" if r < 0.70 else "silent" if (flood and r < 0.88) else
                "sos" if (flood and r < 0.93) else "safe")
        households.append({"size": size, "home": home, "pin": pin, "fate": fate, "members": []})
        n += size

    print(f"Registering {n} people in {len(households)} households...")
    idx = 0
    for h in households:
        code = None
        for k in range(h["size"]):
            idx += 1
            body = {"name": f"Sim {idx:04d}", "phone": f"7{args.seed % 10}{idx:08d}", "home_pincode": h["pin"],
                    "elderly": int(rng.random() < 0.12), "pregnant": int(rng.random() < 0.03)}
            if h["size"] > 1:
                body |= {"group_code": code} if code else {"create_group": True, "group_name": f"Family {idx}"}
            r = api("POST", "/api/citizens/register", body)
            code = code or r["group_code"]
            h["members"].append(r["token"])

    def ping(token, lat, lon, at, battery):
        return api("POST", "/api/citizens/ping", {"lat": lat, "lon": lon, "battery_pct": battery, "sent_at": at.isoformat()},
                   token=token)

    # ---- 17:30 IST: everyone's phone reports in ----
    with ThreadPoolExecutor(args.workers) as ex:
        list(ex.map(lambda a: ping(*a), [
            (t, *jitter(rng, *h["home"], 30), T0 + timedelta(minutes=rng.randint(0, 20)), rng.randint(30, 95))
            for h in households for t in h["members"]]))

    print("Allocating shelters...")
    api("POST", "/api/ops/clock", {"at": (T0 + timedelta(minutes=30)).isoformat(), "speed": 1})
    alloc = api("POST", "/api/ops/allocate")
    print(f"  {alloc['people']} people in {alloc['units']} units, {alloc['unassigned']} without a shelter")

    # ---- evening: everyone acts out their fate ----
    jobs, sos, safe = [], [], []
    for h in households:
        fate = h["fate"]
        if fate == "evacuate":
            me = api("GET", "/api/citizens/me", token=h["members"][0])
            s = me.get("shelter")
            if not s:
                fate = "home"
            else:
                arrive = T0 + timedelta(minutes=rng.randint(60, 300))
                mid = ((h["home"][0] + s["lat"]) / 2, (h["home"][1] + s["lon"]) / 2)
                for t in h["members"]:
                    jobs.append((t, *mid, arrive - timedelta(minutes=30), rng.randint(25, 80)))
                    jobs.append((t, *jitter(rng, s["lat"], s["lon"], 25), arrive, rng.randint(20, 75)))
        if fate in ("home", "safe"):
            for t in h["members"]:
                steps = int((END - T0) / timedelta(minutes=45))
                for step in range(1, steps + 1):  # emergency-mode pings through the night
                    at = T0 + timedelta(minutes=45 * step - rng.randint(0, 15))
                    jobs.append((t, *jitter(rng, *h["home"], 30), at, max(5, 90 - step * 4)))
            if fate == "safe":
                safe.append(h["members"][0])
        if fate == "silent":                      # one more ping, low battery, then nothing
            for t in h["members"]:
                jobs.append((t, *jitter(rng, *h["home"], 20), T0 + timedelta(minutes=rng.randint(40, 90)), rng.randint(5, 30)))
        if fate == "sos":
            sos.append((h["members"][0], h["home"]))

    with ThreadPoolExecutor(args.workers) as ex:
        results = list(ex.map(lambda a: ping(*a), jobs))
    checked = sum(1 for r in results if r and r.get("checked_in"))

    api("POST", "/api/ops/clock", {"at": (T0 + timedelta(hours=6)).isoformat(), "speed": 1})
    for t in safe:
        api("POST", "/api/citizens/safe", token=t)
    notes = ["water entering the house", "elderly parent cannot walk", "on the terrace, water rising", "child with fever"]
    for t, home in sos:
        api("POST", "/api/citizens/sos", {"note": rng.choice(notes), "lat": home[0], "lon": home[1], "battery_pct": 12}, token=t)
    for k in range(max(1, n // 100)):            # feature phones without the app
        api("POST", "/api/sms/inbound", {"from_number": f"+91 6{args.seed % 10}{k:08d}",
                                         "body": rng.choice(["HELP 600042 3 people on roof", "HELP 600100 old man alone",
                                                             "HELP water inside house 600091"]), "secret": SMS_SECRET})

    api("POST", "/api/ops/clock", {"at": END.isoformat(), "speed": 1})
    det = api("POST", "/api/ops/detect")
    rec = api("GET", "/api/ops/reconciliation")
    fates = {f: sum(h["size"] for h in households if h["fate"] == f) for f in ("evacuate", "home", "silent", "sos", "safe")}
    print(f"  fates (people): {fates}")
    print(f"  auto check-ins: {checked}, SOS: {len(sos)}, marked safe: {len(safe)}")
    print(f"  detector: {det['tasks']} rescue tasks, statuses {det['statuses']}")
    print(f"  reconciliation: {rec['counts']}")
    print(f"Replay clock left at {END.isoformat()} (4 Dec 08:30 IST).")


if __name__ == "__main__":
    main()
