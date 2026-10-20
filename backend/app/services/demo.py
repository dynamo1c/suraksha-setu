"""The live Cyclone Michaung demo (docs/DEMO_SCRIPT.md): a world that starts at the warning, before
anything is declared, and plays out as the replay clock moves.

  reset()           warning stage (3 Dec 2023, 08:00 IST): no emergency, Michaung's official shelters on
                    standby, 500 registered (simulated) citizens at home, no locations yet, demo teams gone
  start_reporting() after the official declared the emergency: every simulated phone gets a timeline
                    (evacuate early / late, stay home, stay safe, go silent, press SOS in waves, keypad HELP),
                    written ahead in time; the replay clock reveals it like live data (every read is "<= now")
  start_teams()     simulated rescue teams at their bases (the real team phone signs in with its own code)
  tick()            every few seconds: simulated teams drive / sail to their tasks, rescue and drop off; simulated
                    people answer "have you been rescued?" (a real phone answers itself)
  mark_zones(), sos_wave(), skip(), aftermath(): director shortcuts

Everything simulated is flagged (citizens.sim, teams.sim) and is the only thing reset() deletes.
"""
from __future__ import annotations

import logging
import math
import random
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from shapely.geometry import LineString, Point
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from .. import models as m
from ..core import rescue as rr
from ..core import scenarios as sc
from ..core import wire
from ..core.geo import haversine_m
from . import clock, engine, live, rescue
from .geom import point_wkt, polygon_wkt, to_latlon, to_shape

log = logging.getLogger(__name__)

SCENARIO = "michaung_2023"
WARNING_AT = datetime(2023, 12, 3, 2, 30, tzinfo=timezone.utc)      # 3 Dec 2023, 08:00 IST: rain bands arriving
PEOPLE = 500
VICTIM_PLACE = (12.9745, 80.2205)        # the real victim phone's demo location (Velachery, Vijayanagar)
KEEP_CLEAR_M = 450                       # no simulated home this close to it (its SOS stays its own task)
BBOX = (12.75, 79.95, 13.30, 80.40)      # south, west, north, east

# Rough, approximate flood-prone areas of Michaung (same as scripts/seed_demo.py): name, centre, rx, ry km, severity
HAZARDS = [
    ("Velachery (approx.)", (12.977, 80.218), 1.4, 1.2, 0.90),
    ("Pallikaranai marsh & neighbourhood (approx.)", (12.940, 80.210), 1.6, 1.7, 0.90),
    ("Madipakkam (approx.)", (12.963, 80.200), 1.0, 0.9, 0.80),
    ("Mudichur (approx.)", (12.915, 80.072), 1.3, 1.1, 0.85),
    ("Tambaram - West Tambaram low areas (approx.)", (12.925, 80.110), 1.5, 1.0, 0.70),
    ("Perumbakkam (approx.)", (12.895, 80.197), 1.3, 1.1, 0.75),
    ("Manali / Ennore creek (approx.)", (13.167, 80.265), 1.6, 1.4, 0.80),
]
# Where people live: (area, centre, spread km, share of households, PIN code)
HOME_AREAS = [
    ("Velachery", (12.978, 80.218), 1.5, 0.15, "600042"), ("Pallikaranai", (12.938, 80.208), 1.6, 0.10, "600100"),
    ("Madipakkam", (12.962, 80.199), 1.1, 0.08, "600091"), ("Mudichur", (12.915, 80.072), 1.3, 0.06, "600048"),
    ("Tambaram", (12.925, 80.115), 1.6, 0.07, "600045"), ("Perumbakkam", (12.896, 80.198), 1.3, 0.05, "600100"),
    ("Manali", (13.166, 80.262), 1.6, 0.06, "600068"), ("Adambakkam", (12.990, 80.205), 1.0, 0.05, "600088"),
    ("Guindy", (13.010, 80.215), 1.2, 0.05, "600032"), ("T Nagar", (13.040, 80.234), 1.3, 0.06, "600017"),
    ("Saidapet", (13.022, 80.222), 1.0, 0.05, "600015"), ("Chromepet", (12.951, 80.143), 1.3, 0.05, "600044"),
    ("Medavakkam", (12.918, 80.192), 1.2, 0.05, "600100"), ("Thoraipakkam", (12.940, 80.236), 1.0, 0.04, "600097"),
    ("Kolathur", (13.122, 80.212), 1.2, 0.04, "600099"),
]
TEAMS = [  # name, kind, seats, base
    ("NDRF Boat 1", "boat", 8, (12.990, 80.220)), ("NDRF Boat 2", "boat", 8, (12.945, 80.200)),
    ("Fire & Rescue Boat 3", "boat", 6, (12.925, 80.100)), ("TNFRS Rescue Van", "vehicle", 10, (13.008, 80.212)),
    ("108 Ambulance A", "medical", 4, (12.982, 80.230)), ("Relief Supply Truck", "supply", 2, (13.020, 80.225)),
]
REAL_TEAM_BASE = (13.0105, 80.2135)       # team "Alpha" (the real rescue phone) waits at Guindy

FEMALE = ["Lakshmi", "Priya", "Kavitha", "Meena", "Divya", "Anitha", "Revathi", "Sangeetha", "Deepa", "Saranya", "Malar",
          "Selvi", "Gowri", "Nithya", "Janani", "Bhavani", "Kalaivani", "Shanthi", "Vasuki", "Ramya", "Ayesha", "Fathima",
          "Mary", "Jency"]
MALE = ["Karthik", "Suresh", "Ramesh", "Murugan", "Senthil", "Arun", "Vignesh", "Prakash", "Mani", "Rajesh", "Kumar",
        "Saravanan", "Balaji", "Ganesh", "Dinesh", "Velu", "Anand", "Siva", "Raja", "Selvam", "Imran", "Abdul", "John", "Joseph"]
INITIALS = "ABCDGJKMNPRSTV"


def _km(lat: float) -> tuple[float, float]:
    return 1 / 111.32, 1 / (111.32 * math.cos(math.radians(lat)))


def _blob(lat, lon, rx, ry, n=10, wobble=0.15):
    dlat, dlon = _km(lat)
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        k = 1 + wobble * math.sin(3 * a + lat * 7)
        pts.append((round(lat + k * ry * dlat * math.sin(a), 5), round(lon + k * rx * dlon * math.cos(a), 5)))
    return pts


def _hazard_polys():
    from shapely.geometry import Polygon
    return [(h[0], Polygon([(lo, la) for la, lo in _blob(h[1][0], h[1][1], h[2], h[3])]), h[4]) for h in HAZARDS]


# ---------- reset ----------

def _sim_ids(db: Session) -> list[int]:
    return list(db.scalars(select(m.Citizen.id).where(m.Citizen.sim.is_(True))).all())


def reset(db: Session) -> dict:
    """Back to the warning: nothing declared, the clock at 3 Dec 08:00 IST, 500 people at home."""
    from . import scenario as scn
    ems = [e.id for e in db.scalars(select(m.Emergency).where(m.Emergency.scenario == SCENARIO)).all()]
    ids = {"e": ems or [-1]}
    # everything that belongs to a Michaung emergency (the archive replay and earlier demo runs)
    for q in [
        "DELETE FROM task_events WHERE task_id IN (SELECT id FROM rescue_tasks WHERE emergency_id = ANY(:e))",
        "DELETE FROM messages WHERE task_id IN (SELECT id FROM rescue_tasks WHERE emergency_id = ANY(:e))",
        "DELETE FROM rescue_tasks WHERE emergency_id = ANY(:e)",
        "DELETE FROM pings WHERE emergency_id = ANY(:e)",
        "DELETE FROM checkins WHERE emergency_id = ANY(:e)",
        "DELETE FROM checkouts WHERE emergency_id = ANY(:e)",
        "DELETE FROM hazard_presence WHERE emergency_id = ANY(:e)",
        "DELETE FROM route_changes WHERE emergency_id = ANY(:e)",
        "DELETE FROM assignments WHERE emergency_id = ANY(:e)",
        "DELETE FROM evac_orders WHERE emergency_id = ANY(:e)",
        "DELETE FROM broadcasts WHERE emergency_id = ANY(:e)",
        "DELETE FROM citizen_reports WHERE emergency_id = ANY(:e)",
        "DELETE FROM location_stats WHERE emergency_id = ANY(:e)",
        "DELETE FROM hazard_zones WHERE emergency_id = ANY(:e)",
        "DELETE FROM role_assignments WHERE shelter_id IN (SELECT id FROM shelters WHERE emergency_id = ANY(:e))",
        "DELETE FROM shelter_requests WHERE shelter_id IN (SELECT id FROM shelters WHERE emergency_id = ANY(:e))",
        "DELETE FROM shelters WHERE emergency_id = ANY(:e)",
        "DELETE FROM emergencies WHERE id = ANY(:e)",
    ]:
        db.execute(text(q), ids)
    # the simulated people (old seed / earlier runs), their families and everything about them
    old = [c for c in db.execute(text("SELECT id FROM citizens WHERE sim OR name LIKE 'Sim %' OR name LIKE 'SMS %'")).scalars()]
    if old:
        p = {"c": old}
        for q in ["DELETE FROM pings WHERE citizen_id = ANY(:c)", "DELETE FROM checkins WHERE citizen_id = ANY(:c)",
                  "DELETE FROM checkouts WHERE citizen_id = ANY(:c)", "DELETE FROM hazard_presence WHERE citizen_id = ANY(:c)",
                  "DELETE FROM citizen_skills WHERE citizen_id = ANY(:c)", "DELETE FROM role_assignments WHERE citizen_id = ANY(:c)",
                  "DELETE FROM broadcast_recipients WHERE citizen_id = ANY(:c)", "DELETE FROM shelter_requests WHERE citizen_id = ANY(:c)",
                  "UPDATE citizen_reports SET citizen_id = NULL WHERE citizen_id = ANY(:c)",
                  "UPDATE sms_log SET citizen_id = NULL WHERE citizen_id = ANY(:c)",
                  "DELETE FROM sms_outbox WHERE citizen_id = ANY(:c)",
                  "DELETE FROM citizens WHERE id = ANY(:c)"]:
            db.execute(text(q), p)
        db.execute(text("DELETE FROM groups g WHERE NOT EXISTS (SELECT 1 FROM citizens c WHERE c.group_id = g.id)"))
    # demo teams; the real team(s) back to available at their base
    sim_teams = list(db.scalars(select(m.Team.id).where(m.Team.sim.is_(True))).all())
    if sim_teams:
        db.execute(text("UPDATE rescue_tasks SET team_id = NULL WHERE team_id = ANY(:t)"), {"t": sim_teams})
        db.execute(text("DELETE FROM messages WHERE team_id = ANY(:t)"), {"t": sim_teams})
        db.execute(delete(m.Team).where(m.Team.id.in_(sim_teams)))
    for t in db.scalars(select(m.Team)).all():
        t.status = "available"
        t.base_lat, t.base_lon = REAL_TEAM_BASE
    # a real team's last fix may be from another city (earlier tests): it starts from its base until the phone reports
    db.execute(text("UPDATE team_members SET last_lat = NULL, last_lon = NULL, last_fix_at = NULL"))
    # road blocks marked in Chennai during earlier runs
    db.execute(text("DELETE FROM road_blocks WHERE ST_Intersects(area, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"),
               {"s": BBOX[0], "w": BBOX[1], "n": BBOX[2], "e": BBOX[3]})
    # Chennai's official (fixed) shelters wait on standby until an official opens them
    db.execute(text("""UPDATE shelters SET status = 'standby', supplies = '{}'::json, desk_code = NULL
                       WHERE kind = 'official' AND ST_Intersects(location, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"""),
               {"s": BBOX[0], "w": BBOX[1], "n": BBOX[2], "e": BBOX[3]})
    db.execute(text("UPDATE sms_outbox SET status = 'expired' WHERE status IN ('queued', 'sending')"))
    # the real citizen phone(s): no SOS / safe / help left over from rehearsals
    db.execute(text("UPDATE citizens SET sos_at = NULL, sos_note = NULL, sos_handled_at = NULL, marked_safe_at = NULL WHERE NOT sim"))
    db.flush()
    made = _make_people(db)
    scn.enter_without_emergency(db, SCENARIO, WARNING_AT)
    db.commit()
    live.publish("demo", {"reset": True})
    return {"clock": clock.status(), "people": made["people"], "households": made["households"],
            "shelters_standby": db.scalar(text("SELECT count(*) FROM shelters WHERE kind='official' AND status='standby' "
                                               "AND ST_Intersects(location, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"),
                                          {"s": BBOX[0], "w": BBOX[1], "n": BBOX[2], "e": BBOX[3]})}


def _make_people(db: Session) -> dict:
    """500 registered people in households, homes pinned (with consent), none with a location yet."""
    rnd = random.Random(2023)
    from ..core import shelter_ops as so
    skills_pool = (["labour"] * 10 + ["cook"] * 8 + ["driver"] * 6 + ["teacher"] * 4 + ["electrician"] * 3 + ["plumber"] * 3 +
                   ["first_aid"] * 4 + ["nurse"] * 2 + ["doctor"] * 1 + ["pharmacist"] * 1 + ["security"] * 2 +
                   ["fisher"] * 3 + ["boat"] * 1 + ["swimmer"] * 3 + ["childcare"] * 2 + ["ncc_nss"] * 2 + ["carpenter"] * 2)
    shares = [a[3] for a in HOME_AREAS]
    people = households = 0
    n_phone = 0
    now = clock.now()
    while people < PEOPLE:
        area = rnd.choices(HOME_AREAS, weights=shares)[0]
        name, (clat, clon), spread, _, pin = area
        dlat, dlon = _km(clat)
        for _ in range(20):
            r, a = spread * math.sqrt(rnd.random()), rnd.random() * 2 * math.pi
            lat, lon = clat + r * dlat * math.sin(a), clon + r * dlon * math.cos(a)
            if haversine_m((lat, lon), VICTIM_PLACE) > KEEP_CLEAR_M:
                break
        size = rnd.choices([1, 2, 3, 4, 5, 6], weights=[10, 18, 24, 26, 14, 8])[0]
        family = rnd.choice(["Raman", "Krishnan", "Subramanian", "Pillai", "Nadar", "Mudaliar", "Iyer", "Basha", "Fernando", "Reddy"])
        g = m.Group(code=_code(db), name=f"{family} family")
        db.add(g)
        db.flush()
        households += 1
        for k in range(size):
            if people >= PEOPLE:
                break
            age = rnd.randint(30, 60) if k == 0 else rnd.choice([rnd.randint(2, 17), rnd.randint(18, 45), rnd.randint(60, 85)])
            female = rnd.random() < 0.5
            first = rnd.choice(FEMALE if female else MALE)
            n_phone += 1
            smart = rnd.random() < (0.97 if 14 <= age < 65 else 0.7)
            c = m.Citizen(name=f"{first} {rnd.choice(INITIALS)}.", phone=f"71{n_phone:08d}", token=secrets.token_urlsafe(32),
                          language="ta", group_id=g.id, home_pincode=pin, smartphone=smart, sim=True,
                          elderly=1 if age >= 65 else 0, disabled=1 if rnd.random() < 0.03 else 0,
                          pregnant=1 if female and 20 <= age <= 38 and rnd.random() < 0.08 else 0,
                          age=age, gender="female" if female else "male", relation="self" if k == 0 else rnd.choice(["spouse", "child", "parent", "sibling"]),
                          blood_group=rnd.choice(["O+", "B+", "A+", "AB+", "O-", "B-"]),
                          medical_notes=rnd.choice([None] * 12 + ["diabetic (insulin)", "asthma", "wheelchair user", "heart patient", "on dialysis"]),
                          home_lat=round(lat + rnd.uniform(-0.0001, 0.0001), 6), home_lon=round(lon + rnd.uniform(-0.0001, 0.0001), 6),
                          consent_at=now - timedelta(days=rnd.randint(5, 200)), created_at=now - timedelta(days=200),
                          volunteer=age >= 18 and rnd.random() < 0.5, uplink_seq=0)
            db.add(c)
            db.flush()
            if age >= 18 and rnd.random() < 0.35:
                db.add(m.CitizenSkill(citizen_id=c.id, skill=rnd.choice(skills_pool)))
            people += 1
    return {"people": people, "households": households}


def _code(db: Session) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        if not db.scalar(select(m.Group.id).where(m.Group.code == code)):
            return code


# ---------- the timeline of the simulated phones (after the declaration) ----------

def start_reporting(db: Session) -> dict:
    """Plan each simulated household's next 30 hours and write it ahead in time (pings, check-ins,
    SOS, safe). The replay clock reveals it: nothing appears before its time."""
    em = engine.active_emergency(db)
    if em is None:
        raise ValueError("declare the emergency first")
    t0 = clock.now()
    rnd = random.Random(int(t0.timestamp()) // 3600)
    hz = _hazard_polys()
    cits = db.scalars(select(m.Citizen).where(m.Citizen.sim.is_(True))).all()
    # wipe an earlier timeline of this emergency (pressing the button twice)
    db.execute(text("DELETE FROM pings WHERE emergency_id = :e AND citizen_id IN (SELECT id FROM citizens WHERE sim)"), {"e": em.id})
    db.execute(text("DELETE FROM checkins WHERE emergency_id = :e AND citizen_id IN (SELECT id FROM citizens WHERE sim)"), {"e": em.id})
    db.execute(text("UPDATE citizens SET sos_at = NULL, sos_note = NULL, marked_safe_at = NULL, last_via = NULL WHERE sim"))
    homes: dict[int, list[m.Citizen]] = {}
    for c in cits:
        homes.setdefault(c.group_id, []).append(c)
    assign = {a.unit_key: a for a in db.scalars(select(m.Assignment).where(m.Assignment.emergency_id == em.id)).all()}
    pings, checkins, sos, safe = [], [], [], []
    fates: dict[str, int] = {}
    outage_at = t0 + timedelta(hours=6, minutes=10)
    # only households inside the declared boundary (+3 km, the emergency's scope) report: privacy by design
    scope_shape = to_shape(em.zone).buffer(0.027)
    outside = 0
    for gid, members in homes.items():
        home = (members[0].home_lat, members[0].home_lon)
        pt = Point(home[1], home[0])
        if not scope_shape.contains(pt):
            outside += 1
            continue
        zone = next(((n, s) for n, poly, s in hz if poly.buffer(0.004).contains(pt)), None)
        a = assign.get(f"g:{gid}")
        r = rnd.random()
        if zone:
            fate = ("early" if r < 0.30 else "late" if r < 0.52 else "stay" if r < 0.80 else "silent" if r < 0.95 else "keypad")
        else:
            fate = ("early" if r < 0.22 else "safe" if r < 0.62 else "stay" if r < 0.92 else "silent")
        if fate in ("early", "late") and (a is None or a.shelter_id is None):
            fate = "stay"
        fates[fate] = fates.get(fate, 0) + 1
        phones = [c for c in members if c.smartphone]
        bat = {c.id: rnd.randint(55, 100) for c in members}
        # when people leave, and the path they walk
        leave = t0 + timedelta(minutes=rnd.randint(15, 150)) if fate == "early" else \
            t0 + timedelta(minutes=rnd.randint(300, 560)) if fate == "late" else None
        path = None
        if leave and a is not None:
            line = to_shape(a.route) if a.route is not None else None
            sh = db.get(m.Shelter, a.shelter_id)
            dest = to_latlon(sh.location)
            path = line if line is not None and line.length > 0 else LineString([(home[1], home[0]), (dest[1], dest[0])])
        speed_kmh = rnd.uniform(2.6, 4.2) * (0.7 if any((c.elderly or c.disabled) for c in members) else 1.0)
        silent_from = (outage_at if zone and zone[0].startswith("Pallikaranai") else t0 + timedelta(minutes=rnd.randint(120, 480))) \
            if fate == "silent" else None
        horizon = t0 + timedelta(hours=30)
        length_km = path.length * 111.32 * math.cos(math.radians(home[0])) if path is not None else 0
        arrive_t = leave + timedelta(hours=length_km / speed_kmh) if path is not None else None
        for c in phones:
            t = t0 + timedelta(minutes=rnd.randint(0, 12))
            while t < horizon:
                if silent_from and t >= silent_from:
                    break
                pos, step = home, 15
                if path is not None and t >= leave:
                    f = min(1.0, (t - leave).total_seconds() / 3600 * speed_kmh / max(length_km, 0.05))
                    p = path.interpolate(f, normalized=True)
                    pos, step = (p.y, p.x), (5 if f < 1.0 else 30)
                b = max(5, bat[c.id] - int((t - t0).total_seconds() / 3600 * (5 if fate == "silent" else 3)))
                pings.append({"c": c.id, "e": em.id, "lat": pos[0] + rnd.uniform(-0.00004, 0.00004),
                              "lon": pos[1] + rnd.uniform(-0.00004, 0.00004), "b": b, "t": t})
                t += timedelta(minutes=step)
        if arrive_t is not None and arrive_t < horizon:
            # the whole family checks in on arrival (phones or not)
            checkins += [{"c": mbr.id, "e": em.id, "s": a.shelter_id, "t": arrive_t} for mbr in members]
        if fate == "safe":
            t = t0 + timedelta(minutes=rnd.randint(40, 480))
            safe += [{"c": c.id, "t": t} for c in members]
        if fate == "stay" and zone and rnd.random() < 0.65:
            # SOS waves: Velachery first, then Pallikaranai / Madipakkam, then the southern suburbs
            n = zone[0]
            base = 3.2 if n.startswith("Velachery") else 6.4 if n.startswith(("Pallikaranai", "Madipakkam")) else 9.0
            t = t0 + timedelta(hours=base, minutes=rnd.randint(0, 50))
            who = rnd.choice(phones or members)
            what = rnd.choice(["water rising", "trapped", "water rising", "medical"])
            sos.append({"c": who.id, "t": t, "n": f"[app] [{what}] {len(members)} {'person' if len(members) == 1 else 'people'}"})
        if fate == "keypad" and members:
            t = t0 + timedelta(hours=rnd.uniform(4, 10))
            sos.append({"c": members[-1].id, "t": t, "n": "[SMS] HELP water inside house"})
    if pings:
        db.execute(text("INSERT INTO pings (citizen_id, emergency_id, location, battery_pct, source, sent_at, received_at) "
                        "VALUES (:c, :e, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), :b, 'app', :t, :t)"), pings)
    if checkins:
        db.execute(text("INSERT INTO checkins (emergency_id, citizen_id, shelter_id, method, at) VALUES (:e, :c, :s, 'auto', :t)"), checkins)
    for s in sos:
        db.execute(text("UPDATE citizens SET sos_at = :t, sos_note = :n WHERE id = :c"), s)
    for s in safe:
        db.execute(text("UPDATE citizens SET marked_safe_at = :t WHERE id = :c"), s)
    db.commit()
    live.publish("demo", {"reporting": True})
    return {"households": len(homes) - outside, "outside_boundary": outside, "fates": fates, "pings": len(pings), "checkins": len(checkins), "sos": len(sos),
            "first_sos_at": min((s["t"] for s in sos), default=None), "outage_at": outage_at}


# ---------- director shortcuts ----------

def mark_zones(db: Session) -> int:
    """The flood zones an official would draw (if they did not draw their own)."""
    em = engine.active_emergency(db)
    if em is None:
        raise ValueError("declare the emergency first")
    have = {z.name for z in db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id)).all()}
    n = 0
    for name, (la, lo), rx, ry, sev in HAZARDS:
        if name in have:
            continue
        db.add(m.HazardZone(emergency_id=em.id, name=name, kind="flood", severity=sev,
                            area=polygon_wkt(_blob(la, lo, rx, ry)), source="official", updated_at=clock.now()))
        n += 1
    db.commit()
    live.publish("hazard", {"added": n})
    return n


def sos_wave(db: Session, n: int = 6) -> int:
    """A burst of SOS right now from people still at home inside the flood zones (who have not asked yet)."""
    em = engine.active_emergency(db)
    if em is None:
        raise ValueError("declare the emergency first")
    now = clock.now()
    hz = _hazard_polys()
    inside = engine.checked_in(db, em)
    cand = []
    for c in db.scalars(select(m.Citizen).where(m.Citizen.sim.is_(True), m.Citizen.smartphone.is_(True))).all():
        if c.id in inside or (c.sos_at and c.sos_at <= now) or (c.marked_safe_at and c.marked_safe_at <= now):
            continue
        if any(poly.contains(Point(c.home_lon, c.home_lat)) for _, poly, _ in hz):
            cand.append(c)
    rnd = random.Random(int(now.timestamp()))
    rnd.shuffle(cand)
    picked, seen = [], set()
    for c in cand:
        if c.group_id in seen:
            continue
        seen.add(c.group_id)
        c.sos_at, c.sos_note = now, f"[app] [{rnd.choice(['water rising', 'trapped', 'medical'])}] {rnd.randint(1, 5)} people"
        db.add(m.Ping(citizen_id=c.id, emergency_id=em.id, location=point_wkt(c.home_lat, c.home_lon), battery_pct=rnd.randint(20, 70),
                      source="app", sent_at=now, received_at=now))
        picked.append(c.id)
        if len(picked) >= n:
            break
    db.commit()
    from . import jobs
    jobs.detect_soon()
    return len(picked)


def skip(db: Session, minutes: int) -> dict:
    """Jump the replay clock (the detector re-scores everyone at the new time)."""
    st = clock.status()
    clock.set_simulated(clock.now() + timedelta(minutes=minutes), st.get("speed", 1.0))
    engine.save_clock(db)
    db.commit()
    live.publish("clock", clock.status())
    from . import jobs
    jobs.detect_soon(0.5)
    return clock.status()


# ---------- simulated rescue teams ----------

ACTION = {v: k for k, v in wire.ACTIONS.items()}
SPEED_KMH = {"boat": 8.0, "vehicle": 22.0, "medical": 25.0, "supply": 20.0, "foot": 4.5}
ON_SCENE_MIN = 8
CONFIRM_AFTER_MIN = 3


def start_teams(db: Session) -> list[dict]:
    out = []
    now = clock.now()
    for name, kind, seats, (la, lo) in TEAMS:
        if db.scalar(select(m.Team.id).where(m.Team.name == name)):
            continue
        t = rescue.new_team(db, name, kind, seats)
        t.sim, t.base_lat, t.base_lon = True, la, lo
        db.add(m.TeamMember(team_id=t.id, name="crew", phone=None, token=secrets.token_urlsafe(32), uplink_seq=0,
                            last_lat=la, last_lon=lo, last_fix_at=now, last_seen_at=now, last_via="data", battery=90))
        out.append({"id": t.id, "name": name, "kind": kind})
    db.commit()
    live.publish("team", {"demo": len(out)})
    return out


def _events(db: Session, t: m.RescueTask) -> dict:
    out = {}
    for kind, at in db.execute(select(m.TaskEvent.kind, m.TaskEvent.at).where(m.TaskEvent.task_id == t.id)).all():
        out[kind] = max(at, out.get(kind, at))
    return out


def tick(db: Session) -> int:
    """Move the simulated teams through their tasks on the replay clock; simulated people confirm."""
    now = clock.now()
    em = engine.active_emergency(db)
    if em is None:
        return 0
    acted = 0
    for team in db.scalars(select(m.Team).where(m.Team.sim.is_(True))).all():
        mem = db.scalars(select(m.TeamMember).where(m.TeamMember.team_id == team.id)).first()
        if mem is None:
            continue
        tasks = db.scalars(select(m.RescueTask).where(m.RescueTask.team_id == team.id, m.RescueTask.status.in_(rr.WITH_TEAM))
                           .order_by(m.RescueTask.updated_at)).all()
        work = next((t for t in tasks if t.status in ("en_route", "on_scene", "searching")), None) or \
            next((t for t in tasks if t.status == "assigned"), None)
        if work is None:
            continue
        ev = _events(db, work)
        lat, lon = rescue.task_target(db, work)

        def act(name, **kw):
            u = wire.Uplink(seq=0, action=ACTION[name], action_task=work.id, **kw)
            return rescue._team_action(db, mem, team, u, "data")
        if work.status == "assigned" and now - ev.get("assign", now) >= timedelta(minutes=1):
            act("en_route")
            acted += 1
        elif work.status == "en_route":
            start = (mem.last_lat, mem.last_lon) if mem.last_lat is not None else (team.base_lat, team.base_lon)
            d = haversine_m(start, (lat, lon))
            began = ev.get("en_route", now)
            need_s = d / (SPEED_KMH.get(team.kind, 8) / 3.6)
            f = 1.0 if need_s <= 1 else min(1.0, (now - began).total_seconds() / need_s)
            # move along the straight line (boats) / a road-ish line from where the team was
            mem.last_lat = start[0] + (lat - start[0]) * min(1, f + 0.02)
            mem.last_lon = start[1] + (lon - start[1]) * min(1, f + 0.02)
            mem.last_fix_at = mem.last_seen_at = now
            if f >= 1.0 or d < 60:
                mem.last_lat, mem.last_lon = lat, lon
                act("on_scene")
                acted += 1
            live.publish("team", {"id": team.id, "lat": mem.last_lat, "lon": mem.last_lon})
        elif work.status == "on_scene" and now - ev.get("on_scene", now) >= timedelta(minutes=ON_SCENE_MIN):
            people = len(work.citizen_ids or [])
            real = db.scalar(select(m.Citizen.id).where(m.Citizen.id.in_(work.citizen_ids or [-1]), m.Citizen.sim.is_(False)))
            place = 0 if real else _nearest_open_shelter(db, lat, lon)
            # a task with a real phone waits for its own YES; simulated people are taken to a shelter
            act("rescued", action_count=people, action_place=place or 0)
            acted += 1
    # simulated people confirm their rescue a few minutes after the team's report
    for t in db.scalars(select(m.RescueTask).where(m.RescueTask.emergency_id == em.id, m.RescueTask.status == rr.AWAITING)).all():
        ev = _events(db, t)
        if now - ev.get("rescued", now) < timedelta(minutes=CONFIRM_AFTER_MIN):
            continue
        sims = db.scalars(select(m.Citizen).where(m.Citizen.id.in_(t.citizen_ids or [-1]), m.Citizen.sim.is_(True))).all()
        real = db.scalar(select(m.Citizen.id).where(m.Citizen.id.in_(t.citizen_ids or [-1]), m.Citizen.sim.is_(False)))
        if sims and not real:
            rescue.citizen_uplink(db, sims[0], em, wire.Uplink(seq=0, reply=1, reply_task=t.id), "app")
            acted += 1
    if acted:
        db.commit()
    return acted


def _nearest_open_shelter(db: Session, lat: float, lon: float) -> Optional[int]:
    best = None
    for s in db.scalars(select(m.Shelter).where(m.Shelter.status == "open")).all():
        d = haversine_m((lat, lon), to_latlon(s.location))
        if best is None or d < best[0]:
            best = (d, s.id)
    return best[1] if best else None


def aftermath(db: Session) -> dict:
    """Jump to the morning after the peak: most people in shelters; the workforce screens have a crowd."""
    st = skip(db, 0)
    return st


def status(db: Session) -> dict:
    from . import scenario as scn
    em = engine.active_emergency(db)
    sims = db.scalar(text("SELECT count(*) FROM citizens WHERE sim"))
    out = {"scenario": scn.current(), "clock": clock.status(), "emergency": {"id": em.id, "name": em.name} if em else None,
           "people": sims, "teams_sim": db.scalar(text("SELECT count(*) FROM teams WHERE sim")),
           "teams_real": db.scalar(text("SELECT count(*) FROM teams WHERE NOT sim")),
           "victim_place": VICTIM_PLACE, "real_team_base": REAL_TEAM_BASE,
           "real_teams": [{"id": t.id, "name": t.name, "code": t.code, "status": t.status}
                          for t in db.scalars(select(m.Team).where(m.Team.sim.is_not(True)).order_by(m.Team.id)).all()]}
    if em:
        now = clock.now()
        out.update({
            "zones": db.scalar(select(text("count(*)")).select_from(m.HazardZone).where(m.HazardZone.emergency_id == em.id)),
            "reporting": db.scalar(text("SELECT count(DISTINCT citizen_id) FROM pings WHERE emergency_id = :e"), {"e": em.id}) > 0,
            "heard_now": db.scalar(text("SELECT count(DISTINCT citizen_id) FROM pings WHERE emergency_id = :e AND sent_at <= :t"), {"e": em.id, "t": now}),
            "sheltered": len(engine.checked_in(db, em)),
            "tasks_open": db.scalar(text("SELECT count(*) FROM rescue_tasks WHERE emergency_id = :e AND status = 'open'"), {"e": em.id}),
            "next_sos_at": db.scalar(text("SELECT min(sos_at) FROM citizens WHERE sim AND sos_at > :t"), {"t": now}),
            "tasks_active": db.scalar(text("SELECT count(*) FROM rescue_tasks WHERE emergency_id = :e AND status = ANY(:a)"),
                                      {"e": em.id, "a": sorted(rr.ACTIVE)}),
            # the real phones in the demo (the victim): when last heard, SOS / safe
            "real_people": [{"id": r[0], "name": r[1], "last_at": r[2], "sos": r[3] is not None and (r[4] is None or r[4] < r[3]),
                             "safe": r[4] is not None and (r[3] is None or r[4] >= r[3])}
                            for r in db.execute(text("""SELECT c.id, c.name, max(p.sent_at), c.sos_at, c.marked_safe_at
                                FROM citizens c LEFT JOIN pings p ON p.citizen_id = c.id AND p.emergency_id = :e AND p.sent_at <= :t
                                WHERE c.sim IS NOT TRUE AND c.smartphone GROUP BY c.id ORDER BY max(p.sent_at) DESC NULLS LAST LIMIT 4"""),
                                {"e": em.id, "t": now}).all()],
        })
    return out
