"""Stress test: many phones, several dashboards, an SMS gateway and officials, all at once.

Runs against the Michaung demo (it RESETS the demo first and again at the end):
  1. demo reset -> declare with the recommended boundary + every official shelter -> 500 simulated
     people report -> +6 h (about 32,000 pings, 20+ rescue tasks: a realistic database)
  2. registers N load phones (phones 97000xxxxx, home pins inside the boundary)
  3. for DURATION seconds, at the same time:
       - every phone keeps a long-poll (/sync?wait=25) open and uploads a Wire v1 packet every UP_EVERY s
         (1-3 fixes walking; 6 % press SOS once, 4 % mark SAFE)
       - DASHBOARDS dashboards poll the dashboard's 20 endpoints every 5 s with ETags (as api.getFresh)
       - the SMS gateway delivers SMS_PER_S texts a second (HELP / SAFE / SHELTER <pin> / STATUS / S2 packets)
       - an official allocates, runs the detector, blocks and clears a road, asks for group suggestions
  4. checks: no 5xx, every acked packet stored, every SOS phone in a rescue task, latency per endpoint
  5. deletes the load phones (DELETE /api/citizens/me) and resets the demo

    python scripts/stress_test.py [--phones 300] [--duration 120] [--keep]

Needs httpx on the host (pip install httpx). Reads the codec from backend/app/core/wire.py.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import random
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app.core import wire  # noqa: E402  (pure Python, no DB)

BASE = os.environ.get("SURAKSHA_URL", "http://localhost:8000")
KEY = os.environ.get("SURAKSHA_OFFICIAL_KEY", "suraksha2026")
OFF = {"X-Official-Key": KEY}
DASH_PATHS = ["/api/ops/clock", "/api/scenarios", "/api/emergencies/active", "/api/hazards", "/api/shelters", "/api/roads",
              "/api/sensors", "/api/data/storm", "/api/data/rivers", "/api/data/severity", "/api/data/weather",
              "/api/roads/risk", "/api/ops/feed?limit=60", "/api/ops/route-changes?limit=500", "/api/ops/route-network",
              "/api/ops/rescue-tasks", "/api/ops/people", "/api/ops/reconciliation", "/api/ops/sos-callbacks",
              "/api/ops/reports", "/api/teams"]

lat_ms: dict[str, list[float]] = defaultdict(list)
status: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
errors: list[str] = []


def label(path: str) -> str:
    p = path.split("?")[0]
    for k in ("/api/citizens/sync", "/api/ops/rescue-tasks/group", "/api/roads/"):
        if p.startswith(k):
            return k + ("…" if not p.endswith(k) else "")
    return p


async def call(cl: httpx.AsyncClient, method: str, path: str, *, name: str | None = None, **kw) -> httpx.Response | None:
    t0 = time.perf_counter()
    try:
        r = await cl.request(method, BASE + path, **kw)
    except Exception as e:                                     # timeouts, refused connections
        status[name or label(path)][0] += 1
        errors.append(f"{method} {path}: {type(e).__name__} {e}")
        return None
    lat_ms[name or label(path)].append((time.perf_counter() - t0) * 1000)
    status[name or label(path)][r.status_code] += 1
    if r.status_code >= 500:
        errors.append(f"{method} {path}: HTTP {r.status_code} {r.text[:160]}")
    return r


def server_now(r: httpx.Response) -> datetime:
    ms = int(r.headers["x-clock"].split(";")[0])
    return datetime.fromtimestamp(ms / 1000, timezone.utc)


# ---------------------------------------------------------------- setup

async def remove_leftovers(cl: httpx.AsyncClient, n: int) -> None:
    """Load phones left by an interrupted run (registering an existing phone returns its token)."""
    gone = 0
    for k in range(0, n, 50):
        async def one(i):
            nonlocal gone
            r = await call(cl, "POST", "/api/citizens/register", json={"name": "x", "phone": f"97000{i:05d}"})
            if r is not None and r.status_code == 200 and r.json().get("token"):
                d = await call(cl, "DELETE", "/api/citizens/me", headers={"X-Citizen-Token": r.json()["token"]})
                gone += d is not None and d.status_code == 200
        await asyncio.gather(*(one(i) for i in range(k, min(n, k + 50))))
    print(f"  removed {gone} load phones (new or left over)")


async def setup(cl: httpx.AsyncClient) -> dict:
    print("setup: demo reset, declare, 500 simulated people, +6 h …")
    t0 = time.time()
    await call(cl, "POST", "/api/demo/reset", headers=OFF, timeout=120)
    w = (await call(cl, "GET", "/api/ops/warning")).json()
    ring = w["recommendation"]["ring"]
    pv = (await call(cl, "POST", "/api/ops/shelter-plan/preview", headers=OFF, json={"zone": ring}, timeout=120)).json()
    r = await call(cl, "POST", "/api/emergencies", headers=OFF, timeout=180,
                   json={"name": "Cyclone Michaung - Chennai", "kind": "cyclone", "zone": ring,
                         "shelters": {"official": [o["id"] for o in pv["official"]], "facilities": [], "camps": []}})
    em = r.json()
    await call(cl, "POST", "/api/demo/start-reporting", headers=OFF, timeout=180)
    await call(cl, "POST", "/api/demo/zones", headers=OFF)
    await call(cl, "POST", "/api/demo/skip", headers=OFF, json={"minutes": 360})
    await call(cl, "POST", "/api/demo/teams", headers=OFF)
    print(f"  ready in {time.time() - t0:.1f} s · emergency {em.get('id')} · {len(pv['official'])} shelters")
    lats = [p[0] for p in ring]
    lons = [p[1] for p in ring]
    return {"ring": ring, "bbox": (min(lats), min(lons), max(lats), max(lons))}


def inside(pt, ring) -> bool:
    x, y, n, ok = pt[1], pt[0], len(ring), False
    for i in range(n):
        (y1, x1), (y2, x2) = ring[i], ring[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            ok = not ok
    return ok


class Phone:
    def __init__(self, i: int, home: tuple[float, float]):
        self.i, self.phone, self.home = i, f"97000{i:05d}", home
        self.pos = list(home)
        self.token = None
        self.cid = None
        self.seq = 0
        self.acked = 0
        self.v = None
        self.sos = random.random() < 0.06
        self.safe = not self.sos and random.random() < 0.04
        self.sent_sos = self.sent_safe = False
        self.state_changes = 0


async def register(cl, ph: Phone):
    r = await call(cl, "POST", "/api/citizens/register", json={
        "name": f"Load {ph.i:04d}", "phone": ph.phone, "create_group": True, "consent": True, "pin": "1234",
        "home_lat": ph.home[0], "home_lon": ph.home[1]})
    if r is not None and r.status_code == 200:
        ph.token, ph.cid = r.json()["token"], r.json()["citizen_id"]


# ---------------------------------------------------------------- actors

async def phone_poll(cl, ph: Phone, stop: float):
    h = {"X-Citizen-Token": ph.token}
    while time.time() < stop:
        q = f"?wait=25&v={ph.v}" if ph.v is not None else ""
        r = await call(cl, "GET", "/api/citizens/sync" + q, headers=h, timeout=40,
                       name="/api/citizens/sync (long-poll)" if q else "/api/citizens/sync")
        if r is None or r.status_code != 200:
            await asyncio.sleep(2)
            continue
        v = r.json().get("v")
        if ph.v is not None and v != ph.v:
            ph.state_changes += 1
        ph.v = v


async def phone_up(cl, ph: Phone, stop: float, every: float):
    h = {"X-Citizen-Token": ph.token, "Content-Type": "application/octet-stream"}
    await asyncio.sleep(random.random() * every)
    clock = None
    while time.time() < stop:
        if clock is None:
            r = await call(cl, "GET", "/api/ops/clock")
            clock = server_now(r) if r is not None else datetime.now(timezone.utc)
        fixes = []
        for k in range(random.randint(1, 3)):
            ph.pos[0] += random.uniform(-0.0004, 0.0004)
            ph.pos[1] += random.uniform(-0.0004, 0.0004)
            fixes.append(wire.Fix(clock - timedelta(seconds=30 * (2 - k)), ph.pos[0], ph.pos[1]))
        ph.seq += 1
        u = wire.Uplink(seq=ph.seq, fixes=fixes, battery_pct=random.randint(20, 95), state_v=ph.v or 0)
        if ph.sos and not ph.sent_sos and random.random() < 0.3:
            u.sos, u.note, ph.sent_sos = True, "[load] water rising", True
        elif ph.safe and not ph.sent_safe and random.random() < 0.3:
            u.safe, ph.sent_safe = True, True
        r = await call(cl, "POST", "/api/citizens/up", headers=h, content=wire.encode_uplink(u))
        if r is not None and r.status_code == 200:
            ph.acked = max(ph.acked, r.json().get("a", 0))
            clock = server_now(r)
        await asyncio.sleep(every * random.uniform(0.8, 1.2))


async def dashboard(cl, n: int, stop: float):
    etags: dict[str, str] = {}
    await asyncio.sleep(n * 0.7)
    while time.time() < stop:
        async def one(p):
            h = dict(OFF)
            if p in etags:
                h["If-None-Match"] = etags[p]
            r = await call(cl, "GET", p, headers=h, timeout=60, name="dash " + p.split("?")[0])
            if r is not None and r.status_code == 200 and r.headers.get("etag"):
                etags[p] = r.headers["etag"]
        await asyncio.gather(*(one(p) for p in DASH_PATHS))
        await asyncio.sleep(5)


async def sms_gateway(cl, rate: float, stop: float, pincodes: list[str], s2_phones: list[Phone]):
    i = 0
    while time.time() < stop:
        i += 1
        k = random.random()
        num = f"96000{random.randint(0, 99999):05d}"
        if k < 0.25:
            body = random.choice(["HELP water inside house", "HELP 3 people on roof", "HELP old man cannot walk"])
        elif k < 0.45:
            body = "SAFE"
        elif k < 0.65:
            body = f"SHELTER {random.choice(pincodes)}"
        elif k < 0.75:
            body = "STATUS"
        elif s2_phones:
            ph = random.choice(s2_phones)                 # an app phone whose data died: its packet by SMS
            ph.seq += 1
            r = await call(cl, "GET", "/api/ops/clock")
            now = server_now(r) if r is not None else datetime.now(timezone.utc)
            u = wire.Uplink(seq=ph.seq, fixes=[wire.Fix(now, ph.pos[0], ph.pos[1])], battery_pct=40)
            body, num = "S2 " + wire.b64e(wire.encode_uplink(u)), ph.phone
        else:
            body = "SAFE"
        await call(cl, "POST", "/api/ops/demo/sms", headers=OFF, json={"from_number": num, "body": body},
                   name="sms " + body.split(" ")[0])
        await asyncio.sleep(1 / rate)


async def official(cl, stop: float, bbox):
    s, w, n, e = bbox
    while time.time() < stop:
        await call(cl, "POST", "/api/ops/allocate", headers=OFF, timeout=120)
        await call(cl, "POST", "/api/ops/detect", headers=OFF, timeout=120)
        lat, lon = random.uniform(s, n), random.uniform(w, e)
        r = await call(cl, "POST", "/api/roads", headers=OFF, timeout=60, name="/api/roads (block)",
                       json={"lat": lat, "lon": lon, "radius_m": 60, "status": "flooded", "cause": "flooding", "source": "report"})
        await call(cl, "POST", "/api/ops/rescue-tasks/group-suggest", headers=OFF, timeout=60,
                   json={"circle": [12.9745, 80.2205, 2000]})
        await call(cl, "GET", "/api/ops/dispatch-plan", headers=OFF, timeout=60)
        await asyncio.sleep(10)
        if r is not None and r.status_code == 200 and r.json().get("id"):
            await call(cl, "PATCH", f"/api/roads/{r.json()['id']}?status=cleared", headers=OFF, name="/api/roads (clear)")
        await asyncio.sleep(5)


# ---------------------------------------------------------------- main

async def cleanup(cl, phones):
    print("\ncleanup: deleting load phones, resetting the demo")
    for k in range(0, len(phones), 25):
        await asyncio.gather(*(call(cl, "DELETE", "/api/citizens/me", headers={"X-Citizen-Token": p.token},
                                    name="cleanup") for p in phones[k:k + 25]))
    await call(cl, "POST", "/api/demo/reset", headers=OFF, timeout=120)


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))] if xs else float("nan")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phones", type=int, default=300)
    ap.add_argument("--duration", type=int, default=120)
    ap.add_argument("--up-every", type=float, default=10.0, help="seconds between a phone's packets (real app: 120-1800)")
    ap.add_argument("--foreground", type=float, default=1.0,
                    help="share of phones with the app open (long-poll); real use ~0.2, the rest sync every 15 min")
    ap.add_argument("--dashboards", type=int, default=4)
    ap.add_argument("--sms-per-s", type=float, default=2.0)
    ap.add_argument("--no-official", action="store_true", help="no allocations / road blocks during the load")
    ap.add_argument("--keep", action="store_true", help="keep the load phones and the demo state")
    a = ap.parse_args()
    random.seed(7)
    limits = httpx.Limits(max_connections=a.phones * 2 + 200, max_keepalive_connections=a.phones * 2 + 200)
    async with httpx.AsyncClient(limits=limits, timeout=60) as cl:
        # Every declare texts the registered real phones through the gateway phone: no real SMS while testing.
        was = (await call(cl, "GET", "/api/demo/status", headers=OFF)).json().get("sms_paused", False)
        await call(cl, "POST", "/api/ops/sms-pause", headers=OFF, json={"paused": True})
        try:
            return await run(cl, a)
        finally:
            await call(cl, "POST", "/api/ops/sms-pause", headers=OFF, json={"paused": was})


async def run(cl, a):
    if True:
        await remove_leftovers(cl, a.phones)
        env = await setup(cl)
        s, w, n, e = env["bbox"]
        homes = []
        while len(homes) < a.phones:
            pt = (random.uniform(s, n), random.uniform(w, e))
            if inside(pt, env["ring"]):
                homes.append(pt)
        phones = [Phone(i, h) for i, h in enumerate(homes)]
        t0 = time.time()
        for k in range(0, len(phones), 50):
            await asyncio.gather(*(register(cl, p) for p in phones[k:k + 50]))
        phones = [p for p in phones if p.token]
        print(f"registered {len(phones)} load phones in {time.time() - t0:.1f} s")
        await call(cl, "POST", "/api/ops/allocate", headers=OFF, timeout=180)
        sh = (await call(cl, "GET", "/api/shelters", headers=OFF)).json()
        pins = sorted({x["pincode"] for x in sh if x.get("pincode")}) or ["600042"]
        lat_ms.clear(); status.clear(); errors.clear()
        await call(cl, "GET", "/api/ops/perf?reset=true", headers=OFF)

        stop = time.time() + a.duration
        print(f"load: {len(phones)} phones (packet every ~{a.up_every:.0f} s, {a.foreground:.0%} long-polling), {a.dashboards} dashboards, "
              f"{a.sms_per_s}/s SMS, official actions — {a.duration} s")
        fg = [p for p in phones if random.random() < a.foreground]
        tasks = [phone_poll(cl, p, stop) for p in fg] + [phone_up(cl, p, stop, a.up_every) for p in phones]
        tasks += [dashboard(cl, i, stop) for i in range(a.dashboards)]
        tasks += [sms_gateway(cl, a.sms_per_s, stop, pins, phones[: max(1, len(phones) // 20)])]
        if not a.no_official:
            tasks.append(official(cl, stop, env["bbox"]))
        try:
            await asyncio.gather(*tasks)
        except BaseException:
            if not a.keep:
                await cleanup(cl, phones)
            raise

        server = (await call(cl, "GET", "/api/ops/perf", headers=OFF)).json()

        # ------------------------------------------------ checks
        print("\nchecks:")
        await asyncio.sleep(4)                                  # the detector runs a moment after an SOS
        await call(cl, "POST", "/api/ops/detect", headers=OFF, timeout=120)
        tasks_now = (await call(cl, "GET", "/api/ops/rescue-tasks", headers=OFF)).json()
        if not isinstance(tasks_now, list):
            raise SystemExit(f"rescue tasks: {tasks_now} (another run reset the demo?)")
        in_task = {p["id"] for t in tasks_now for p in t["people"]}
        stored = 0
        for p in phones:
            r = await call(cl, "GET", "/api/citizens/my-data", headers={"X-Citizen-Token": p.token}, name="check my-data")
            if r is not None and r.status_code == 200:
                stored += r.json()["locations"]["count"]
        sos_sent = [p for p in phones if p.sent_sos]
        missing_sos = [p.phone for p in sos_sent if p.cid not in in_task]
        acked_total = sum(p.acked for p in phones)
        sent_total = sum(p.seq for p in phones)
        state_changes = sum(p.state_changes for p in phones)
        print(f"  packets sent {sent_total}, highest acked seq total {acked_total} ({acked_total / max(1, sent_total):.1%})")
        print(f"  fixes stored for the load phones: {stored}")
        print(f"  SOS sent {len(sos_sent)}, not in any rescue task {len(missing_sos)} {missing_sos[:5]}")
        print(f"  long-poll state changes delivered: {state_changes}")
        fives = sum(c for s_ in status.values() for code, c in s_.items() if code >= 500)
        fails = sum(c for s_ in status.values() for code, c in s_.items() if code == 0)
        total = sum(c for s_ in status.values() for c in s_.values())
        print(f"  requests {total}, 5xx {fives}, network errors {fails}")
        print("\nCLIENT-SIDE latency (ms; at 1,000+ connections the one-process client adds its own delay)")
        print("                                                 n     p50     p95     p99     max  codes")
        for k in sorted(lat_ms, key=lambda k: -pct(lat_ms[k], 0.95)):
            xs = lat_ms[k]
            codes = " ".join(f"{c}:{n_}" for c, n_ in sorted(status[k].items()))
            print(f"  {k[:44]:44} {len(xs):5} {statistics.median(xs):7.0f} {pct(xs, .95):7.0f} {pct(xs, .99):7.0f} {max(xs):7.0f}  {codes}")
        print("\nSERVER-SIDE time per route (ms; excludes the test client's own delays)")
        print("                                                     n     p50     p95     p99     max  5xx")
        for x in server[:30]:
            print(f"  {x['route'][:48]:48} {x['n']:5} {x['p50_ms']:7.0f} {x['p95_ms']:7.0f} {x['p99_ms']:7.0f} {x['max_ms']:7.0f}  {x['errors']}")
        if errors:
            print(f"\nfirst errors ({len(errors)}):")
            for e_ in errors[:12]:
                print("  ", e_)

        if not a.keep:
            await cleanup(cl, phones)
        ok = fives == 0 and fails == 0 and not missing_sos
        print("\nRESULT:", "PASS" if ok else "FAIL")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
