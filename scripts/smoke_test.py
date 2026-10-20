"""End-to-end smoke test against a running API (no extra packages needed).

    python scripts/smoke_test.py              # defaults to http://localhost:8000
    python scripts/smoke_test.py http://192.168.1.10:8000

Plays a mini Cyclone Michaung scenario in Velachery, Chennai, and checks every
major feature. Run it on a fresh database (docker compose down -v; up -d).
"""
import json
import os
import random
import sys
import urllib.error
import urllib.request

API = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
SECRET = os.environ.get("SMS_GATEWAY_SECRET", "change-me")
OFFICIAL_KEY = os.environ.get("SURAKSHA_OFFICIAL_KEY", "suraksha2026")
results = []


def call(method, path, body=None, token=None, expect=200, official=True):
    req = urllib.request.Request(API + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json",
                                          **({"X-Official-Key": OFFICIAL_KEY} if official else {}),
                                          **({"X-Citizen-Token": token} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            status, data = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, data = e.code, e.read()
    out = json.loads(data) if data else None
    if status != expect:
        raise AssertionError(f"{method} {path} -> {status}: {out}")
    return out


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def box(lat, lon, d):
    return [[lat - d, lon - d], [lat - d, lon + d], [lat + d, lon + d], [lat + d, lon - d]]


VELACHERY = (12.9791, 80.2209)
phone = lambda: "9" + "".join(random.choice("0123456789") for _ in range(9))  # noqa: E731

print(f"Testing {API}\n")
check("health", call("GET", "/api/health")["ok"])
call("POST", "/api/ops/clock", {"at": "2023-12-04T03:00:00Z", "speed": 1}, official=False, expect=401)
call("GET", "/api/ops/clock", official=False)
check("official writes need the passcode; public reads do not", True)

# Replay starts on the morning of 4 Dec 2023, as Michaung's rain peaks over Chennai.
call("POST", "/api/ops/clock", {"at": "2023-12-04T03:00:00Z", "speed": 1})

# Pings outside an emergency must NOT be stored (privacy).
r0 = call("POST", "/api/citizens/register", {"name": "Early Bird", "phone": phone()})
idle = call("POST", "/api/citizens/ping", {"lat": VELACHERY[0], "lon": VELACHERY[1]}, token=r0["token"])
check("no tracking without an emergency", idle["tracking"] is False and idle["stored"] == 0)

em = call("POST", "/api/emergencies", {"name": "Cyclone Michaung (replay)", "kind": "cyclone",
                                       "zone": box(12.98, 80.22, 0.08)})
check("declare emergency", em["id"] > 0)
call("POST", "/api/hazards", {"kind": "flood", "severity": 0.9, "area": box(*VELACHERY, 0.01)})

s_near = call("POST", "/api/shelters", {"name": "Govt School A", "lat": 12.990, "lon": 80.232, "capacity": 4,
                                        "pincode": "600042", "address": "Velachery Main Rd"})["id"]
s_far = call("POST", "/api/shelters", {"name": "Community Hall B", "lat": 13.005, "lon": 80.245, "capacity": 50,
                                       "pincode": "600020", "address": "Adyar"})["id"]
# A big shelter right inside the severe flood zone: nobody should be sent there while B has room.
s_wet = call("POST", "/api/shelters", {"name": "Flooded Hall C", "lat": VELACHERY[0] + 0.002, "lon": VELACHERY[1],
                                       "capacity": 100, "address": "Velachery"})["id"]

# A family of three, plus three people on their own.
fam = call("POST", "/api/citizens/register", {"name": "Lakshmi", "phone": phone(), "create_group": True,
                                              "home_pincode": "600042", "elderly": 1})
code = fam["group_code"]
check("family group created", bool(code))
members = [fam] + [call("POST", "/api/citizens/register", {"name": n, "phone": phone(), "group_code": code,
                                                           "home_pincode": "600042"}) for n in ("Ravi", "Meena")]
solos = [call("POST", "/api/citizens/register", {"name": n, "phone": phone(), "home_pincode": "600042"})
         for n in ("Arjun", "Fatima", "Joseph")]
everyone = members + solos
for i, p in enumerate(everyone):
    r = call("POST", "/api/citizens/ping", {"lat": VELACHERY[0] + i * 1e-4, "lon": VELACHERY[1], "battery_pct": 60},
             token=p["token"])
check("pings stored during emergency", r["tracking"] and r["stored"] == 1)

alloc = call("POST", "/api/ops/allocate")
check("everyone allocated", alloc["unassigned"] == 0 and alloc["people"] == 6, alloc)
fam_shelters = {call("GET", "/api/citizens/me", token=p["token"])["shelter"]["id"] for p in members}
check("family kept together", len(fam_shelters) == 1, fam_shelters)
shelters = {s["id"]: s for s in call("GET", "/api/shelters")}
check("capacity respected", shelters[s_near]["assigned"] <= 4, shelters[s_near])
check("shelter inside severe flood zone not used", shelters[s_wet]["assigned"] == 0 and shelters[s_wet]["hazard"] >= 0.4,
      shelters[s_wet])
check("elderly counted at the family's shelter (not used for allocation)",
      sum(x["needs"]["assigned"]["elderly"] for x in shelters.values()) == 1, [x["needs"] for x in shelters.values()])
call("PATCH", f"/api/shelters/{s_far}", {"supplies": {"food": "low", "water": "ok", "notes": "need 200 food packets"}})
sup = {x["id"]: x for x in call("GET", "/api/shelters")}[s_far]["supplies"]
check("shelter supply status saved", sup.get("food") == "low" and sup.get("notes") == "need 200 food packets", sup)

pack = call("GET", "/api/citizens/offline-pack", token=solos[0]["token"])
check("offline pack has shelters, contacts, hazards",
      len(pack["shelters"]) == 3 and pack["contacts"] and pack["hazards"])

# Shelter A floods and closes -> its people move to B, nobody else moves.
call("PATCH", f"/api/shelters/{s_near}", {"status": "closed"})
moved = call("POST", "/api/ops/allocate")
after = {call("GET", "/api/citizens/me", token=p["token"])["shelter"]["id"] for p in everyone}
check("shelter closed -> everyone rerouted to open shelter", after == {s_far}, after)
call("PATCH", f"/api/shelters/{s_near}", {"status": "open"})

# Joseph walks into the shelter -> automatic check-in.
far = shelters[s_far]
r = call("POST", "/api/citizens/ping", {"lat": far["lat"], "lon": far["lon"], "battery_pct": 40},
         token=solos[2]["token"])
check("auto check-in at shelter", r["checked_in"], r)

# Fatima marks herself safe, Arjun presses SOS.
call("POST", "/api/citizens/safe", token=solos[1]["token"])
call("POST", "/api/citizens/sos", {"note": "water at chest level", "lat": VELACHERY[0], "lon": VELACHERY[1]},
     token=solos[0]["token"])

# Three hours pass. The family's phones went silent inside the flood zone.
call("POST", "/api/ops/clock", {"at": "2023-12-04T06:00:00Z", "speed": 1})
det = call("POST", "/api/ops/detect")
tasks = call("GET", "/api/ops/rescue-tasks")
ids_in_tasks = {p["id"] for t in tasks for p in t["people"]}
fam_ids = {p["citizen_id"] for p in members}
check("silent family in flood zone -> rescue task", fam_ids <= ids_in_tasks, tasks)
check("SOS person in a rescue task", solos[0]["citizen_id"] in ids_in_tasks)
check("safe / checked-in people NOT in tasks",
      solos[1]["citizen_id"] not in ids_in_tasks and solos[2]["citizen_id"] not in ids_in_tasks)
# One task for the people near each other; a SEVERE zone with people still inside also gets a zone
# sweep (18 Oct) that counts the same people.
clusters = [t for t in tasks if t.get("kind", "cluster") != "zone"]
check("nearby people merged into one task", len(clusters) == 1, [(t.get("kind"), len(t["people"])) for t in tasks])
check("tasks explain themselves", all(t["reasons"] for t in tasks))

call("POST", "/api/ops/detect")    # the background detector re-runs every minute
rerun = call("GET", "/api/ops/rescue-tasks")
check("open task keeps its id when the detector re-runs",
      [t["id"] for t in rerun] == [t["id"] for t in tasks], ([t["id"] for t in tasks], [t["id"] for t in rerun]))

team = call("POST", "/api/teams", {"name": "NDRF Boat 3", "kind": "boat", "capacity": 8})
call("POST", f"/api/ops/rescue-tasks/{clusters[0]['id']}/act", {"team_id": team["id"]})
call("POST", "/api/ops/detect")
again = call("GET", "/api/ops/rescue-tasks")
check("assigned task survives re-detection",
      any(t["id"] == clusters[0]["id"] and t["status"] == "assigned" for t in again), [(t["id"], t["status"]) for t in again])

# Feature-phone user with no app texts for help.
sms = call("POST", "/api/sms/inbound", {"from_number": "+91 " + phone(), "body": "HELP 600042 roof", "secret": SECRET})
check("SMS HELP from unregistered phone accepted", sms["kind"] == "HELP" and "HELP received" in sms["reply"])
cb = call("GET", "/api/ops/sos-callbacks")
check("SMS HELP without location shows in call-back list", any("roof" in (c["note"] or "") for c in cb), cb)
sms2 = call("POST", "/api/sms/inbound", {"from_number": phone(), "body": "SHELTER 600042", "secret": SECRET})
check("SMS SHELTER <pincode> replies with a shelter", "Govt School A" in (sms2["reply"] or ""), sms2)
call("POST", "/api/sms/inbound", {"from_number": phone(), "body": "HELP", "secret": "wrong"}, expect=403)
check("SMS gateway rejects wrong secret", True)

# Field sensor sees water rising on a road.
call("POST", "/api/sensors/nodes", {"id": "SN-01", "name": "Velachery subway", "lat": 12.985, "lon": 80.226})
r = call("POST", "/api/sensors/readings", {"node_id": "SN-01", "water_cm": 45, "secret": SECRET})
roads = call("GET", "/api/roads")
check("sensor above threshold -> road marked flooded", r["road"] == "flooded" and any(x["source"] == "sensor" for x in roads))
r = call("POST", "/api/sensors/readings", {"node_id": "SN-01", "water_cm": 25, "secret": SECRET})
check("hysteresis: 25 cm does not clear yet", r["road"] is None)
r = call("POST", "/api/sensors/readings", {"node_id": "SN-01", "water_cm": 10, "secret": SECRET})
check("water falls -> road cleared", r["road"] == "cleared")

feed = call("GET", "/api/ops/feed")
call("GET", "/api/ops/feed", official=False, expect=401)
check("live feed shows SMS and sensor readings",
      any(i["type"] == "sms" and i["kind"] == "HELP" for i in feed) and
      sum(i["type"] == "sensor" for i in feed) == 3, [(i["type"], i.get("kind")) for i in feed])

# AI road risk: every key road is rated and explained; one click turns a road into a flooded block.
risk = call("GET", "/api/roads/risk")["corridors"]
check("road risk rates every key road", len(risk) >= 10 and all("level" in c and "reasons" in c for c in risk))
blk = call("POST", "/api/roads/risk/PAL-200/block")
again = call("POST", "/api/roads/risk/PAL-200/block")
roads = call("GET", "/api/roads")
check("block a risky road from the model (once)", again["already"] and blk["id"] == again["id"] and
      any(x["ref"] == "risk:PAL-200" and x["source"] == "ai" for x in roads))
call("PATCH", f"/api/roads/{blk['id']}?status=cleared")

# Dashboard demo buttons: SMS and sensor go through the real gateway paths; secrets stay server side.
call("POST", "/api/ops/demo/sms", {"from_number": phone(), "body": "SHELTER 600042"}, official=False, expect=401)
d = call("POST", "/api/ops/demo/sms", {"from_number": phone(), "body": "SHELTER 600042"})
spike = call("POST", "/api/ops/demo/sensor", {"water_cm": 45})
reset = call("POST", "/api/ops/demo/sensor", {"water_cm": 5})
check("dashboard demo SMS + sensor spike/reset", d["kind"] == "SHELTER" and spike["road"] == "flooded"
      and reset["road"] == "cleared", (d, spike, reset))
cb_id = call("GET", "/api/ops/sos-callbacks")[0]["id"]
call("POST", f"/api/ops/sos-callbacks/{cb_id}/handled")
check("call-back marked handled leaves the list", cb_id not in {c["id"] for c in call("GET", "/api/ops/sos-callbacks")})
hz = call("GET", "/api/hazards")[0]
call("PATCH", f"/api/hazards/{hz['id']}", {"severity": 0.95})
check("official can adjust a zone's severity", call("GET", "/api/hazards")[0]["severity"] == 0.95)
call("POST", "/api/hazards/apply-suggested-severity", expect=409)
check("apply suggested severity refuses without weather data", True)

# Routes are stored per household; blocking a road ON a route reroutes exactly those households.
import time  # noqa: E402
call("POST", "/api/ops/allocate")
me = call("GET", "/api/citizens/me", token=members[0]["token"])
check("household has a stored walking route", me["route"] and len(me["route"]["line"]["coordinates"]) >= 2, me.get("route"))
coords = me["route"]["line"]["coordinates"]
k = len(coords) // 2
stretch = [[coords[k - 1][1], coords[k - 1][0]], [coords[k][1], coords[k][0]]] if len(coords) > 2 else \
          [[coords[0][1], coords[0][0]], [coords[1][1], coords[1][0]]]
blk = call("POST", "/api/roads", {"line": stretch, "trim_m": 0, "status": "flooded", "cause": "flooding",
                                  "road_name": "Smoke Test Road"})
for _ in range(20):
    me2 = call("GET", "/api/citizens/me", token=members[0]["token"])
    if me2.get("notice"):
        break
    time.sleep(0.5)
changes = call("GET", "/api/ops/route-changes")
check("road on the route blocked -> household rerouted with the reason on the phone",
      me2.get("notice") and "Smoke Test Road is flooded" in me2["notice"]["text"]
      and any(c["road_block_id"] == blk["id"] for c in changes), me2.get("notice"))
call("GET", "/api/sms/outbox?secret=wrong", expect=403)
check("SMS outbox reachable for the gateway phone", isinstance(call("GET", f"/api/sms/outbox?secret={SECRET}"), list))
call("PATCH", f"/api/roads/{blk['id']}?status=cleared")

# Zones only block routes when an official switches it on; the preview says who would be affected.
zone = box(*VELACHERY, 0.004)
pv = call("POST", "/api/hazards/preview", {"area": zone})
check("zone preview counts affected households", "households" in pv and "shelters_inside" in pv, pv)
hz = call("POST", "/api/hazards", {"name": "Smoke impassable", "kind": "flood", "severity": 0.9, "area": zone})
check("new zones do not block routes by default", not next(h for h in call("GET", "/api/hazards") if h["id"] == hz["id"])["blocks_routes"])
call("PATCH", f"/api/hazards/{hz['id']}", {"blocks_routes": True})
check("official can switch a zone to block routes", next(h for h in call("GET", "/api/hazards") if h["id"] == hz["id"])["blocks_routes"])
call("DELETE", f"/api/hazards/{hz['id']}")

# Boundary-first shelters: facilities inside the boundary, activated in one click.
call("POST", "/api/facilities/import", {"facilities": [
    {"source": "official", "source_ref": "official:smoke:1", "list_name": "Smoke list", "designated": True, "name": "Smoke Relief Centre",
     "kind": "relief_centre", "lat": 13.010, "lon": 80.250, "capacity": 120},
    {"source": "osm", "source_ref": "osm:n999999999", "name": "Smoke School", "kind": "school", "lat": 13.012, "lon": 80.252, "capacity": 300},
    {"source": "osm", "source_ref": "osm:n999999998", "name": "Smoke Hospital", "kind": "hospital", "lat": 13.011, "lon": 80.251, "capacity": 80}]})
plan = call("GET", "/api/facilities/in-zone")
check("facilities inside the boundary listed", plan["designated"] >= 1 and plan["hospitals"] >= 1 and plan["counts"].get("school", 0) >= 1, plan["counts"])
act = call("POST", "/api/facilities/activate", {"designated": True})
check("official-list shelters activated in one click", act["activated"] >= 1 and
      any(s["name"] == "Smoke Relief Centre" for s in call("GET", "/api/shelters")), act)

rec = call("GET", "/api/ops/reconciliation")
check("reconciliation counts people", rec["total"] >= 7 and rec["counts"].get("in_shelter") == 1, rec["counts"])

# Live All-India monitor: always answers (live, cached or the committed snapshot).
ov = call("GET", "/api/live/overview", official=False)
check("live overview: 20 river gauges with 7-day forecasts + India weather grid",
      len(ov["gauges"]) == 20 and all(len(g["forecast_7d"]) >= 5 for g in ov["gauges"]) and len(ov["grid"]["points"]) >= 100
      and ov["status"]["floods"] in ("live", "cached", "snapshot"), ov["status"])

# Past-disaster archive: switching away and back must not touch this emergency's people or tasks.
scen = call("GET", "/api/scenarios", official=False)
check("scenario list: live + 5 past disasters", [s["id"] for s in scen["scenarios"]][:2] == ["live", "michaung_2023"]
      and len(scen["scenarios"]) == 6)
call("POST", "/api/scenarios/select", {"id": "fengal_2024"}, official=False, expect=401)
before = (call("GET", "/api/ops/reconciliation")["total"], sorted(t["id"] for t in call("GET", "/api/ops/rescue-tasks")))
sel = call("POST", "/api/scenarios/select", {"id": "fengal_2024"})
fengal = call("GET", "/api/ops/reconciliation")
check("switch to Cyclone Fengal: own emergency + zones, none of this test's people",
      sel["current"] == "fengal_2024" and call("GET", "/api/emergencies/active")["scenario"] == "fengal_2024"
      and len(call("GET", "/api/hazards")) == 4 and fengal["total"] < before[0], (sel, fengal["total"]))
call("POST", "/api/scenarios/select", {"id": "michaung_2023"}, expect=409)     # not seeded in this test DB
call("POST", "/api/scenarios/select", {"id": "live"})
after = (call("GET", "/api/ops/reconciliation")["total"], sorted(t["id"] for t in call("GET", "/api/ops/rescue-tasks")))
# (Live mode runs on real time, so the detector may add tasks; it must not lose any.)
check("back to live: same people, every rescue task still there", after[0] == before[0] and set(before[1]) <= set(after[1]),
      (before, after))

call("DELETE", "/api/ops/clock")
passed = sum(ok for _, ok in results)
print(f"\n{passed}/{len(results)} checks passed")
sys.exit(0 if passed == len(results) else 1)
