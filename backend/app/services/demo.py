"""The live demo of a past disaster (docs/DEMO_SCRIPT.md): a world that starts at the warning, before
anything is declared, and plays out as the replay clock moves. Each disaster has its own tactical area
(core/demo_specs.py: Michaung in Chennai, Fengal in Puducherry, Wayanad, Dibrugarh, Dana on the Odisha
coast); only one disaster's simulated population exists at a time.

  reset(sid)        warning stage (Michaung: 3 Dec 2023, 08:00 IST): no emergency, the area's official
                    shelters on standby, 500 registered (simulated) citizens at home, no locations yet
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

import json
import logging
import math
import random
import secrets
from datetime import timedelta
from typing import Optional

from shapely.geometry import LineString, Point
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from .. import models as m
from ..core import rescue as rr
from ..core import demo_specs as ds
from ..core import wire
from ..core.geo import haversine_m
from . import clock, engine, live, rescue
from .geom import point_wkt, polygon_wkt, to_latlon, to_shape

log = logging.getLogger(__name__)

KEEP_CLEAR_M = 450                       # no simulated home this close to the victim phone (its SOS stays its own task)
FEATURE_PREFIX = "90000"                  # unregistered feature phones that text HELP / SAFE / SHELTER
WIRE_EVERY_MIN = 45                       # an app with no data falls back to an S2 text this often
STATE_KEY = "demo_scenario"               # app_state: which disaster's simulated world exists now
MIN_SHELTERS = 12                         # official shelters a tactical area starts with (directory + spec list)


def loaded(db: Session) -> Optional[str]:
    """The disaster whose simulated people exist (None: none yet)."""
    row = db.get(m.AppState, STATE_KEY)
    return (row.value or {}).get("scenario") if row is not None else None


def spec_now(db: Session) -> ds.DemoSpec:
    """The demo being played: the current replay if it is one, else the one loaded, else Michaung."""
    from . import scenario as scn
    cur = scn.current()
    return ds.for_scenario(cur if cur in ds.SPECS else loaded(db))


def _env(sp: ds.DemoSpec) -> dict:
    s, w, n, e = sp.bbox
    return {"s": s, "w": w, "n": n, "e": e}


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


def _hazard_polys(sp: ds.DemoSpec):
    from shapely.geometry import Polygon
    return [(z.name, Polygon([(lo, la) for la, lo in _blob(z.center[0], z.center[1], z.rx_km, z.ry_km)]), z.severity)
            for z in sp.zones]


# ---------- reset ----------

def _sim_ids(db: Session) -> list[int]:
    return list(db.scalars(select(m.Citizen.id).where(m.Citizen.sim.is_(True))).all())


def reset(db: Session, sid: Optional[str] = None) -> dict:
    """Back to the warning of a disaster (`sid`, default: the one on screen): nothing declared, the clock
    at its warning time, 500 people at home in its tactical area."""
    from . import scenario as scn
    sp = ds.for_scenario(sid) if sid else spec_now(db)
    # every demo / archive emergency of every past disaster (one simulated world at a time)
    ems = [e.id for e in db.scalars(select(m.Emergency).where(m.Emergency.scenario.in_(list(ds.SPECS)))).all()]
    ids = {"e": ems or [-1]}
    for q in [
        "DELETE FROM task_events WHERE task_id IN (SELECT id FROM rescue_tasks WHERE emergency_id = ANY(:e))",
        "DELETE FROM messages WHERE task_id IN (SELECT id FROM rescue_tasks WHERE emergency_id = ANY(:e))",
        "DELETE FROM rescue_tasks WHERE emergency_id = ANY(:e)",
        "DELETE FROM demo_sms WHERE emergency_id = ANY(:e)",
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
                  "DELETE FROM sms_log WHERE citizen_id = ANY(:c)",
                  "DELETE FROM sms_outbox WHERE citizen_id = ANY(:c)",
                  "DELETE FROM citizens WHERE id = ANY(:c)"]:
            db.execute(text(q), p)
        db.execute(text("DELETE FROM groups g WHERE NOT EXISTS (SELECT 1 FROM citizens c WHERE c.group_id = g.id)"))
    # every text of the replay (stamped in Dec 2023): earlier demo runs, tests, the simulated phones
    for x in ds.SPECS.values():
        db.execute(text("DELETE FROM sms_log WHERE at BETWEEN :a AND :b"), {"a": x.replay_from, "b": x.replay_to})
        db.execute(text("DELETE FROM sms_outbox WHERE at BETWEEN :a AND :b AND status NOT IN ('queued', 'sending')"),
                   {"a": x.replay_from, "b": x.replay_to})
    # demo teams; the real team(s) back to available at their base
    sim_teams = list(db.scalars(select(m.Team.id).where(m.Team.sim.is_(True))).all())
    if sim_teams:
        db.execute(text("UPDATE rescue_tasks SET team_id = NULL WHERE team_id = ANY(:t)"), {"t": sim_teams})
        db.execute(text("DELETE FROM messages WHERE team_id = ANY(:t)"), {"t": sim_teams})
        db.execute(delete(m.Team).where(m.Team.id.in_(sim_teams)))
    for t in db.scalars(select(m.Team)).all():
        t.status = "available"
        t.base_lat, t.base_lon = sp.real_team_base
    # a real team's last fix may be from another city (earlier tests): it starts from its base until the phone reports
    db.execute(text("UPDATE team_members SET last_lat = NULL, last_lon = NULL, last_fix_at = NULL"))
    # road blocks marked in the demo areas during earlier runs
    for x in ds.SPECS.values():
        db.execute(text("DELETE FROM road_blocks WHERE ST_Intersects(area, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"), _env(x))
    # the area's official (fixed) shelters wait on standby until an official opens them
    # (their names lose the old "DEMO " prefix: the dashboard says once that the set is approximate)
    _official_shelters(db, sp)
    db.execute(text("""UPDATE shelters SET status = 'standby', supplies = '{}'::json, desk_code = NULL,
                              name = regexp_replace(name, '^DEMO ', '')
                       WHERE kind = 'official' AND ST_Intersects(location, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"""), _env(sp))
    db.execute(text("UPDATE sms_outbox SET status = 'expired' WHERE status IN ('queued', 'sending')"))
    # the real citizen phone(s): no SOS / safe / help left over from rehearsals
    db.execute(text("UPDATE citizens SET sos_at = NULL, sos_note = NULL, sos_handled_at = NULL, marked_safe_at = NULL WHERE NOT sim"))
    db.flush()
    made = _make_people(db, sp)
    scn.enter_without_emergency(db, sp.scenario, sp.warning_at)
    row = db.get(m.AppState, STATE_KEY) or m.AppState(key=STATE_KEY)
    row.value = {"scenario": sp.scenario}
    db.add(row)
    db.commit()
    live.publish("demo", {"reset": True})
    return {"scenario": sp.scenario, "clock": clock.status(), "people": made["people"], "households": made["households"],
            "shelters_standby": db.scalar(text("SELECT count(*) FROM shelters WHERE kind='official' AND status='standby' "
                                               "AND ST_Intersects(location, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"), _env(sp))}


def _official_shelters(db: Session, sp: ds.DemoSpec) -> int:
    """A tactical area needs its official (fixed) shelters. Chennai has its list; elsewhere they come from
    the building directory (named schools, colleges, halls from OpenStreetMap, spread out, none inside a
    danger zone), topped up with the spec's own list where the map has few buildings."""
    have = db.scalar(text("SELECT count(*) FROM shelters WHERE kind = 'official' "
                          "AND ST_Intersects(location, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"), _env(sp)) or 0
    if have >= MIN_SHELTERS:
        return 0
    from ..routers.facilities import good_name
    zones = [poly.buffer(0.004) for _, poly, _ in _hazard_polys(sp)]
    picked = [(la, lo) for la, lo in db.execute(text(
        "SELECT ST_Y(location), ST_X(location) FROM shelters WHERE kind = 'official' "
        "AND ST_Intersects(location, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"), _env(sp)).all()]
    added = 0

    def free(lat, lon):
        return not any(z.contains(Point(lon, lat)) for z in zones) and all(haversine_m((lat, lon), q) > 900 for q in picked)
    rows = db.scalars(select(m.Facility).where(
        m.Facility.kind.in_(["school", "college", "community_hall", "marriage_hall", "cyclone_shelter"]),
        text("ST_Intersects(facilities.location, ST_MakeEnvelope(:w, :s, :e, :n, 4326))")).params(**_env(sp))
        .order_by(m.Facility.capacity.desc().nulls_last())).all()
    for f in rows:
        if have + added >= MIN_SHELTERS + 6:
            break
        if not good_name(f.name):
            continue
        lat, lon = to_latlon(f.location)
        if not free(lat, lon):
            continue
        f.designated = True                       # now on the area's (demo) official list
        f.list_name = f.list_name or "Demo official list"
        db.add(m.Shelter(name=f.name, address=f.address or (f.district or ""), pincode=f.pincode, location=f.location,
                         capacity=min(max(f.capacity or 300, 150), 1200), contact_phone=None, supplies={}, facility_id=f.id,
                         status="standby", kind="official", emergency_id=None))
        picked.append((lat, lon))
        added += 1
    for name, (lat, lon), pin, cap in sp.shelters:
        if have + added >= MIN_SHELTERS + 6:
            break
        if db.scalar(select(m.Shelter.id).where(m.Shelter.name == name)) or not free(lat, lon):
            continue
        db.add(m.Shelter(name=name, address="", pincode=pin, location=point_wkt(lat, lon), capacity=cap, contact_phone=None,
                         supplies={}, status="standby", kind="official", emergency_id=None))
        picked.append((lat, lon))
        added += 1
    db.flush()
    return added


def _make_people(db: Session, sp: ds.DemoSpec) -> dict:
    """500 registered people in households, homes pinned (with consent), none with a location yet."""
    rnd = random.Random(2023)
    from ..core import shelter_ops as so
    skills_pool = (["labour"] * 10 + ["cook"] * 8 + ["driver"] * 6 + ["teacher"] * 4 + ["electrician"] * 3 + ["plumber"] * 3 +
                   ["first_aid"] * 4 + ["nurse"] * 2 + ["doctor"] * 1 + ["pharmacist"] * 1 + ["security"] * 2 +
                   ["fisher"] * 3 + ["boat"] * 1 + ["swimmer"] * 3 + ["childcare"] * 2 + ["ncc_nss"] * 2 + ["carpenter"] * 2)
    shares = [a.share for a in sp.homes]
    people = households = 0
    n_phone = 0
    now = clock.now()
    while people < sp.people:
        area = rnd.choices(sp.homes, weights=shares)[0]
        (clat, clon), spread, pin = area.center, area.spread_km, area.pincode
        dlat, dlon = _km(clat)
        for _ in range(20):
            r, a = spread * math.sqrt(rnd.random()), rnd.random() * 2 * math.pi
            lat, lon = clat + r * dlat * math.sin(a), clon + r * dlon * math.cos(a)
            if haversine_m((lat, lon), sp.victim_place) > KEEP_CLEAR_M:
                break
        size = rnd.choices([1, 2, 3, 4, 5, 6], weights=[10, 18, 24, 26, 14, 8])[0]
        family = rnd.choice(sp.families)
        g = m.Group(code=_code(db), name=f"{family} family")
        db.add(g)
        db.flush()
        households += 1
        for k in range(size):
            if people >= sp.people:
                break
            age = rnd.randint(30, 60) if k == 0 else rnd.choice([rnd.randint(2, 17), rnd.randint(18, 45), rnd.randint(60, 85)])
            female = rnd.random() < 0.5
            first = rnd.choice(sp.female if female else sp.male)
            n_phone += 1
            smart = rnd.random() < (0.97 if 14 <= age < 65 else 0.7)
            c = m.Citizen(name=f"{first} {rnd.choice(sp.initials)}.", phone=f"71{n_phone:08d}", token=secrets.token_urlsafe(32),
                          language=sp.language, group_id=g.id, home_pincode=pin, smartphone=smart, sim=True,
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
    sp = spec_now(db)
    zinfo = {z.name: z for z in sp.zones}
    # the same story on every rehearsal: fixed seed, households in a fixed order (by phone number)
    rnd = random.Random(2023)
    hz = _hazard_polys(sp)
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
    texts = []                     # SMS the simulated people will send (delivered by tick() at their time)
    sms_fallback = 0               # households whose app falls back to SMS in the outage zone
    db.execute(text("DELETE FROM demo_sms WHERE emergency_id = :e"), {"e": em.id})
    fates: dict[str, int] = {}
    outage_at = t0 + timedelta(hours=sp.outage_after_h)
    # only households inside the declared boundary (+3 km, the emergency's scope) report: privacy by design
    scope_shape = to_shape(em.zone).buffer(0.027)
    outside = 0
    pallikaranai_stay = 0
    for gid, members in sorted(homes.items(), key=lambda kv: min(c.phone for c in kv[1])):
        home = (members[0].home_lat, members[0].home_lon)
        if gid is None or home[0] is None:
            continue                                   # a feature phone that only ever texted (no household, no home)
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
        # the Wire-by-SMS shot needs a few households of the outage zone who stay home through the outage
        if zone and zone[0].startswith(sp.outage_zone) and fate != "keypad" and pallikaranai_stay < 3:
            fate = "stay"
        if fate == "stay" and zone and zone[0].startswith(sp.outage_zone):
            pallikaranai_stay += 1
        # ... and the keypad-phone shot two households in a flood zone that text SHELTER / STATUS / HELP
        elif zone and fate in ("silent", "stay") and fates.get("keypad", 0) < 2:
            fate = "keypad"
        fates[fate] = fates.get(fate, 0) + 1
        kp = None
        if fate == "keypad":
            kp = next((c for c in members if not c.smartphone), members[-1])
            kp.smartphone = False                          # this household's texter has a keypad phone
        phones = [c for c in members if c.smartphone]
        bat = {c.id: rnd.randint(55, 100) for c in members}
        # when people leave, and the path they walk
        # some early leavers set off at once, so the dashboard shows people walking right after the phones report
        leave = t0 + timedelta(minutes=rnd.randint(2, 12) if rnd.random() < 0.4 else rnd.randint(15, 150)) if fate == "early" else \
            t0 + timedelta(minutes=rnd.randint(300, 560)) if fate == "late" else None
        path = None
        if leave and a is not None:
            line = to_shape(a.route) if a.route is not None else None
            sh = db.get(m.Shelter, a.shelter_id)
            dest = to_latlon(sh.location)
            path = line if line is not None and line.length > 0 else LineString([(home[1], home[0]), (dest[1], dest[0])])
        speed_kmh = rnd.uniform(2.6, 4.2) * (0.7 if any((c.elderly or c.disabled) for c in members) else 1.0)
        outage_zone = bool(zone and zone[0].startswith(sp.outage_zone))
        silent_from = (outage_at if outage_zone else t0 + timedelta(minutes=rnd.randint(120, 480))) \
            if fate == "silent" else None
        # the outage zone's data network dies; SMS still gets through, so the app of people who
        # stayed falls back to Wire v1 by SMS ("S2 ..." every WIRE_EVERY_MIN): heard, not silent.
        data_until = outage_at if fate == "stay" and outage_zone else None
        horizon = t0 + timedelta(hours=30)
        length_km = path.length * 111.32 * math.cos(math.radians(home[0])) if path is not None else 0
        arrive_t = leave + timedelta(hours=length_km / speed_kmh) if path is not None else None
        first = max(t0 - timedelta(seconds=40), em.declared_at or t0)
        for c in phones:
            # every phone's first fix is there when "Phones start reporting" is pressed: they all appear at once
            t = first + timedelta(seconds=rnd.randint(0, 35))
            while t < horizon:
                if (silent_from and t >= silent_from) or (data_until and t >= data_until):
                    break
                pos, step = home, 15
                if path is not None and t >= leave:
                    f = min(1.0, (t - leave).total_seconds() / 3600 * speed_kmh / max(length_km, 0.05))
                    p = path.interpolate(f, normalized=True)
                    pos, step = (p.y, p.x), (2 if f < 1.0 else 30)
                b = max(5, bat[c.id] - int((t - t0).total_seconds() / 3600 * (5 if fate == "silent" else 3)))
                pings.append({"c": c.id, "e": em.id, "lat": pos[0] + rnd.uniform(-0.00004, 0.00004),
                              "lon": pos[1] + rnd.uniform(-0.00004, 0.00004), "b": b, "t": t})
                t += timedelta(minutes=step)
        if data_until:
            sms_fallback += 1
            for c in phones[:1]:                      # one phone per household keeps the SMS feed readable
                t, k = data_until + timedelta(minutes=rnd.randint(5, 35)), 0
                while t < horizon and k < 6:
                    b = max(5, bat[c.id] - int((t - t0).total_seconds() / 3600 * 4))
                    texts.append({"e": em.id, "at": t, "phone": c.phone, "kind": "wire", "body": "",
                                  "data": json.dumps({"lat": home[0] + rnd.uniform(-0.00005, 0.00005),
                                                      "lon": home[1] + rnd.uniform(-0.00005, 0.00005), "b": b})})
                    t += timedelta(minutes=WIRE_EVERY_MIN + rnd.randint(-8, 8))
                    k += 1
        if arrive_t is not None and arrive_t < horizon:
            # the whole family checks in on arrival (phones or not)
            checkins += [{"c": mbr.id, "e": em.id, "s": a.shelter_id, "t": arrive_t} for mbr in members]
        if fate == "safe":
            t = t0 + timedelta(minutes=rnd.randint(40, 480))
            by_sms = members[0] if rnd.random() < 0.3 else None      # "SAFE" texted from a relative's house
            safe += [{"c": c.id, "t": t} for c in members if c is not by_sms]
            if by_sms is not None:
                texts.append({"e": em.id, "at": t, "phone": by_sms.phone, "kind": "text", "body": "SAFE", "data": None})
        if fate == "stay" and zone and rnd.random() < 0.65:
            # SOS waves zone by zone, when the water (or the hillside) reaches them
            t = t0 + timedelta(hours=zinfo[zone[0]].sos_after_h, minutes=rnd.randint(0, 50))
            who = rnd.choice(phones or members)
            what = rnd.choice(sp.sos_texts)
            note = f"[{what}] {len(members)} {'person' if len(members) == 1 else 'people'}"
            if data_until and t >= data_until and who.smartphone:
                # no data any more: the help request goes as an S2 text with the SOS flag
                texts.append({"e": em.id, "at": t, "phone": who.phone, "kind": "wire", "body": "",
                              "data": json.dumps({"lat": home[0], "lon": home[1], "b": max(5, bat[who.id] - 25),
                                                  "sos": True, "note": note})})
            else:
                sos.append({"c": who.id, "t": t, "n": f"[app] {note}"})
        if fate == "keypad" and members:
            # a keypad phone: asks for its shelter by PIN code, maybe its status, then texts HELP
            pin = members[0].home_pincode or "600042"
            texts.append({"e": em.id, "at": t0 + timedelta(minutes=rnd.randint(20, 70)), "phone": kp.phone, "kind": "text",
                          "body": f"SHELTER {pin}", "data": None})
            if rnd.random() < 0.5:
                texts.append({"e": em.id, "at": t0 + timedelta(minutes=rnd.randint(90, 200)), "phone": kp.phone,
                              "kind": "text", "body": "STATUS", "data": None})
            texts.append({"e": em.id, "at": t0 + timedelta(hours=rnd.uniform(4, 10)), "phone": kp.phone, "kind": "text",
                          "body": f"HELP water inside house {len(members)} people", "data": None})
    if pings:
        db.execute(text("INSERT INTO pings (citizen_id, emergency_id, location, battery_pct, source, sent_at, received_at) "
                        "VALUES (:c, :e, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), :b, 'app', :t, :t)"), pings)
    if checkins:
        db.execute(text("INSERT INTO checkins (emergency_id, citizen_id, shelter_id, method, at) VALUES (:e, :c, :s, 'auto', :t)"), checkins)
    for i, (h, body) in enumerate(sp.feature_texts):
        texts.append({"e": em.id, "at": t0 + timedelta(hours=h, minutes=rnd.randint(0, 20)), "phone": f"{FEATURE_PREFIX}{i:05d}",
                      "kind": "text", "body": body, "data": None})
    if texts:
        db.execute(text("INSERT INTO demo_sms (emergency_id, at, phone, kind, body, data, done) "
                        "VALUES (:e, :at, :phone, :kind, :body, CAST(:data AS json), false)"), texts)
    for s in sos:
        db.execute(text("UPDATE citizens SET sos_at = :t, sos_note = :n WHERE id = :c"), s)
    for s in safe:
        db.execute(text("UPDATE citizens SET marked_safe_at = :t WHERE id = :c"), s)
    db.commit()
    live.publish("demo", {"reporting": True})
    return {"households": len(homes) - outside, "outside_boundary": outside, "fates": fates, "pings": len(pings),
            "checkins": len(checkins), "sms": len(texts), "sms_fallback_households": sms_fallback,
            "sos": len(sos) + sum(1 for x in texts if x["body"].startswith("HELP") or '"sos": true' in (x["data"] or "")),
            "first_sos_at": min((s["t"] for s in sos), default=None), "outage_at": outage_at}


# ---------- director shortcuts ----------

def mark_zones(db: Session) -> int:
    """The danger zones an official would draw (if they did not draw their own)."""
    em = engine.active_emergency(db)
    if em is None:
        raise ValueError("declare the emergency first")
    have = {z.name for z in db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id)).all()}
    n = 0
    for z in spec_now(db).zones:
        if z.name in have:
            continue
        db.add(m.HazardZone(emergency_id=em.id, name=z.name, kind=z.kind, severity=z.severity,
                            area=polygon_wkt(_blob(z.center[0], z.center[1], z.rx_km, z.ry_km)), source="official",
                            updated_at=clock.now()))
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
    sp = spec_now(db)
    hz = _hazard_polys(sp)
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
        c.sos_at, c.sos_note = now, f"[app] [{rnd.choice(sp.sos_texts)}] {rnd.randint(1, 5)} people"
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
    for name, kind, seats, (la, lo) in spec_now(db).teams:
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


def _send_sms(db: Session, phone: str, body: str) -> dict:
    """Exactly what the gateway phone does with an incoming text (routers/gateway.py sms_inbound)."""
    from ..config import settings
    from ..routers.gateway import SmsIn, sms_inbound
    return sms_inbound(SmsIn(from_number=phone, body=body, secret=settings.sms_gateway_secret), db)


def deliver_sms(db: Session, em: m.Emergency, limit: int = 60) -> int:
    """The simulated people's texts that are due (replay clock), each handled at its own time, so a
    jump of 6 h still shows them spread over those hours in the SMS log."""
    now = clock.now()
    due = db.scalars(select(m.DemoSms).where(m.DemoSms.emergency_id == em.id, m.DemoSms.done.is_(False),
                                             m.DemoSms.at <= now).order_by(m.DemoSms.at).limit(limit)).all()
    for ev in due:
        ev.done = True
        db.commit()
        try:
            with clock.at(ev.at):
                body = ev.body
                if ev.kind == "wire":
                    c = db.scalars(select(m.Citizen).where(m.Citizen.phone == ev.phone)).first()
                    if c is None:
                        continue
                    d = ev.data or {}
                    u = wire.Uplink(seq=(c.uplink_seq or 0) + 1, fixes=[wire.Fix(ev.at, d["lat"], d["lon"])],
                                    battery_pct=d.get("b"), sos=bool(d.get("sos")), note=d.get("note", ""))
                    body = " ".join(wire.uplink_sms(u))        # one or more "S2 ..." texts, joined as phones do
                _send_sms(db, ev.phone, body)
            if ev.phone.startswith(FEATURE_PREFIX):            # a new feature-phone record: simulated too
                db.execute(text("UPDATE citizens SET sim = true WHERE phone = :p AND sim IS NOT TRUE"), {"p": ev.phone})
                db.commit()
        except Exception:
            db.rollback()
            log.exception("demo SMS %s failed", ev.id)
    return len(due)


def sms_burst(db: Session) -> int:
    """Director: a burst of texts right now (keypad HELP, a SHELTER query, a SAFE, S2 help packets)."""
    em = engine.active_emergency(db)
    if em is None:
        raise ValueError("declare the emergency first")
    now = clock.now()
    rnd = random.Random()
    sp = spec_now(db)
    hz = _hazard_polys(sp)
    stay = []
    for c in db.scalars(select(m.Citizen).where(m.Citizen.sim.is_(True), m.Citizen.sos_at.is_(None),
                                                m.Citizen.marked_safe_at.is_(None), m.Citizen.home_lat.is_not(None))).all():
        pt = Point(c.home_lon, c.home_lat)
        if any(poly.contains(pt) for _, poly, _ in hz) and c.id not in engine.checked_in(db, em):
            stay.append(c)
    rnd.shuffle(stay)
    keypad = [c for c in stay if not c.smartphone][:2]
    apps = [c for c in stay if c.smartphone][:2]
    rows = [{"phone": c.phone, "kind": "text", "body": f"HELP water rising {rnd.randint(2, 5)} people", "data": None} for c in keypad]
    rows += [{"phone": c.phone, "kind": "wire", "body": "",
              "data": {"lat": c.home_lat, "lon": c.home_lon, "b": rnd.randint(8, 30), "sos": True,
                       "note": f"[trapped] {rnd.randint(2, 6)} people"}} for c in apps]
    n = db.scalar(text(f"SELECT count(*) FROM citizens WHERE phone LIKE '{FEATURE_PREFIX}%'")) or 0
    pins = [h.pincode for h in sp.homes]
    rows += [{"phone": f"{FEATURE_PREFIX}{90 + n:05d}", "kind": "text", "body": f"HELP {pins[1 % len(pins)]} water in house 3 people", "data": None},
             {"phone": f"{FEATURE_PREFIX}{91 + n:05d}", "kind": "text", "body": f"SHELTER {pins[0]}", "data": None}]
    for i, x in enumerate(rows):
        db.add(m.DemoSms(emergency_id=em.id, at=now + timedelta(seconds=i), **x))
    db.commit()
    return len(rows)


def tick(db: Session) -> int:
    """Move the simulated teams through their tasks on the replay clock; simulated people text and confirm."""
    now = clock.now()
    em = engine.active_emergency(db)
    if em is None:
        return 0
    acted = deliver_sms(db, em)
    touched = False
    for team in db.scalars(select(m.Team).where(m.Team.sim.is_(True))).all():
        mem = db.scalars(select(m.TeamMember).where(m.TeamMember.team_id == team.id)).first()
        if mem is None:
            continue
        tasks = db.scalars(select(m.RescueTask).where(m.RescueTask.team_id == team.id, m.RescueTask.status.in_(rr.WITH_TEAM))
                           .order_by(m.RescueTask.updated_at)).all()
        work = next((t for t in tasks if t.status in ("en_route", "on_scene", "searching")), None) or \
            next((t for t in tasks if t.status == "assigned"), None)
        if work is None:
            # an idle simulated team still reports where it stands (else dispatch calls its position stale)
            if mem.last_lat is not None and (mem.last_fix_at is None or now - mem.last_fix_at > timedelta(minutes=5)):
                mem.last_fix_at = mem.last_seen_at = now
                touched = True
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
            live.publish("team_pos", {"id": team.id, "lat": mem.last_lat, "lon": mem.last_lon},
                         wake=set(work.citizen_ids or []))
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
            if all(not c.smartphone for c in sims):
                _send_sms(db, sims[0].phone, "YES")          # a keypad phone answers "have you been rescued?" by SMS
            else:
                rescue.citizen_uplink(db, next(c for c in sims if c.smartphone), em,
                                      wire.Uplink(seq=0, reply=1, reply_task=t.id), "app")
            acted += 1
    if acted or touched:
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
    sp = spec_now(db)
    sims = db.scalar(text("SELECT count(*) FROM citizens WHERE sim"))
    out = {"scenario": scn.current(), "clock": clock.status(), "emergency": {"id": em.id, "name": em.name} if em else None,
           "people": sims, "teams_sim": db.scalar(text("SELECT count(*) FROM teams WHERE sim")),
           "teams_real": db.scalar(text("SELECT count(*) FROM teams WHERE NOT sim")),
           "victim_place": sp.victim_place, "real_team_base": sp.real_team_base,
           "victim_label": sp.victim_label, "team_label": sp.team_label, "teams_note": sp.team_kinds_note,
           "warning_at": sp.warning_at, "loaded": loaded(db), "outage_zone": sp.outage_zone,
           "sms_paused": bool((getattr(db.get(m.AppState, "sms_paused"), "value", None) or {}).get("paused")),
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
            "sms_in": db.scalar(text("SELECT count(*) FROM demo_sms WHERE emergency_id = :e AND done"), {"e": em.id}),
            "sms_later": db.scalar(text("SELECT count(*) FROM demo_sms WHERE emergency_id = :e AND NOT done"), {"e": em.id}),
            "next_sms_at": db.scalar(text("SELECT min(at) FROM demo_sms WHERE emergency_id = :e AND NOT done"), {"e": em.id}),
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
