"""Glue between the database and the core algorithms.

Loads the current state of an emergency from PostGIS, runs the pure-Python
core (allocator, stranded detector, reconciliation) and writes results back.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .. import models as m
from ..core import allocator as al
from ..core import rescue as rr
from ..core import stranded as st
from ..core.geo import LatLon, centroid, haversine_m, point_in_polygon
from ..core.reconciliation import reconcile
from . import clock, memo, reroute, routing, scope
from .geom import point_wkt, to_latlon, to_ring

CHECKIN_RADIUS_M = 75.0


# ---------- replay clock persistence ----------

def save_clock(db: Session) -> None:
    row = db.get(m.AppState, "clock") or m.AppState(key="clock")
    row.value = clock.state()
    db.add(row)
    db.commit()


def load_clock(db: Session) -> None:
    row = db.get(m.AppState, "clock")
    clock.restore(row.value if row else None)


# ---------- loading ----------

def active_emergency(db: Session) -> Optional[m.Emergency]:
    return db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True))
                      .order_by(m.Emergency.declared_at.desc())).first()


def hazard_zones(db: Session, em: m.Emergency) -> list[st.HazardZone]:
    rows = db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id)).all()
    return [st.HazardZone(str(z.id), to_ring(z.area), z.severity, z.kind) for z in rows]


class ZoneBlock:
    """An impassable hazard zone, shaped like a RoadBlock for routing and reroute messages."""
    ZONE_CAUSE = {"flood": "flooding", "surge": "flooding", "landslide": "landslide"}

    def __init__(self, z: m.HazardZone):
        self.id = None                    # not a road_blocks row
        self.area, self.status = z.area, "blocked"
        # Reads as "<this> is flooded": a zone's own name is often a short label ("f", "Zone 2").
        label = (z.name or "").strip()
        self.road_name = f"The {z.kind} danger zone {label}".rstrip() if len(label) < 4 else label
        if not label:
            self.road_name = "A danger zone on your route"
        self.cause = self.ZONE_CAUSE.get(z.kind, "other")


def route_blocks(db: Session) -> list:
    """What routing must avoid: blocked / flooded roads ("risky" only warns) and hazard zones an
    official switched to "block routes" in the active emergency."""
    out: list = list(db.scalars(select(m.RoadBlock).where(m.RoadBlock.status.in_(("blocked", "flooded")))).all())
    em = active_emergency(db)
    if em is not None:
        out += [ZoneBlock(z) for z in db.scalars(select(m.HazardZone).where(
            m.HazardZone.emergency_id == em.id, m.HazardZone.blocks_routes.is_(True))).all()]
    return out


def blocked_areas(db: Session) -> list[list[LatLon]]:
    return [to_ring(r.area) for r in route_blocks(db)]


# Everything below only looks at events up to the replay clock's "now", so rewinding the
# replay (e.g. back to 3 Dec after simulating 4 Dec) shows the situation as it was then.

def checked_in(db: Session, em: m.Emergency) -> dict[int, int]:
    """citizen_id -> shelter_id (latest check-in up to now), unless the person checked out after it.
    Cached a moment: a phone packet asks several times, and every check-in publishes (new version)."""
    from . import memo
    return memo.cached(f"checkedin:{em.id}", 3, lambda: _checked_in(db, em), tag=int(clock.now().timestamp()) // 5)


def _checked_in(db: Session, em: m.Emergency) -> dict[int, int]:
    now = clock.now()
    rows = db.execute(select(m.CheckIn.citizen_id, m.CheckIn.shelter_id, m.CheckIn.at)
                      .where(m.CheckIn.emergency_id == em.id, m.CheckIn.at <= now)
                      .order_by(m.CheckIn.at)).all()
    latest = {c: (s, at) for c, s, at in rows}
    for c, at in db.execute(select(m.CheckOut.citizen_id, func.max(m.CheckOut.at))
                            .where(m.CheckOut.emergency_id == em.id, m.CheckOut.at <= now)
                            .group_by(m.CheckOut.citizen_id)).all():
        if c in latest and at >= latest[c][1]:
            del latest[c]
    return {c: s for c, (s, _) in latest.items()}


def _pings_by_citizen(db: Session, em: m.Emergency):
    rows = db.execute(
        select(m.Ping.citizen_id, m.Ping.sent_at, func.ST_Y(m.Ping.location), func.ST_X(m.Ping.location),
               m.Ping.battery_pct)
        .where(m.Ping.emergency_id == em.id, m.Ping.sent_at <= clock.now())
        .order_by(m.Ping.citizen_id, m.Ping.sent_at)
    ).all()
    out: dict[int, list] = defaultdict(list)
    for cid, ts, lat, lon, bat in rows:
        out[cid].append((ts, (lat, lon), bat))
    return out


def _active_flag(at, other, em: m.Emergency, now) -> bool:
    """A SOS / safe flag counts if set during this emergency, up to now, and not overridden later."""
    if at is None:
        return False
    if at < em.declared_at - timedelta(minutes=5) or at > now + timedelta(seconds=30):
        return False
    if other is not None and at < other <= now + timedelta(seconds=30):
        return False
    return True


def _other_emergency_people(db: Session, em: m.Emergency) -> set[int]:
    """Citizens tracked in another emergency but never in this one (e.g. Michaung's simulated
    citizens while another archive scenario is active). They are not part of this emergency."""
    elsewhere = set(db.scalars(select(m.Ping.citizen_id).where(m.Ping.emergency_id != em.id).distinct()).all())
    if not elsewhere:
        return set()
    here = set(db.scalars(select(m.Ping.citizen_id).where(m.Ping.emergency_id == em.id).distinct()).all())
    return elsewhere - here


def _scope_test(em: m.Emergency):
    """lat, lon -> inside the emergency's area (boundary + scope margin)? No boundary = everywhere."""
    from shapely.geometry import Point
    from shapely.prepared import prep
    shape = scope.zone_shape(em)
    if shape is None:
        return lambda lat, lon: True
    p = prep(shape)
    return lambda lat, lon: lat is not None and lon is not None and p.contains(Point(lon, lat))


def person_statuses(db: Session, em: m.Emergency, zones: list[st.HazardZone]) -> list[st.PersonStatus]:
    now = clock.now()
    pings = _pings_by_citizen(db, em)
    inside = checked_in(db, em)
    skip = _other_emergency_people(db, em)
    area = _scope_test(em)
    people = []
    for c in db.scalars(select(m.Citizen)).all():
        if c.id in skip:
            continue
        # Part of this emergency: heard here, or a registered home inside the area (+3 km). Someone whose
        # home is elsewhere and who never reported here is not "unaccounted for" in this emergency.
        if c.id not in pings and c.id not in inside and not area(c.home_lat, c.home_lon)                 and not (c.sos_at is not None or c.marked_safe_at is not None):
            continue
        # Never pinged here, but sent HELP / SAFE that belongs to another emergency (e.g. an SMS-only
        # feature phone in Michaung while another scenario is active): not part of this one either.
        flagged = c.sos_at is not None or c.marked_safe_at is not None
        if c.id not in pings and flagged and not (_active_flag(c.sos_at, c.marked_safe_at, em, now)
                                                   or _active_flag(c.marked_safe_at, c.sos_at, em, now)):
            continue
        hist = pings.get(c.id, [])
        last = hist[-1] if hist else None
        people.append(st.PersonStatus(
            id=str(c.id),
            last_location=last[1] if last else None,
            last_ping_at=last[0] if last else None,
            ping_count=len(hist),
            battery_pct=last[2] if last else None,
            dwell_in_hazard_s=st.dwell_time_s([(t, loc) for t, loc, _ in hist[-50:]], zones) if hist else 0.0,
            checked_in=c.id in inside,
            marked_safe=_active_flag(c.marked_safe_at, c.sos_at, em, now),
            sos=_active_flag(c.sos_at, c.marked_safe_at, em, now) and not (c.sos_handled_at and c.sos_handled_at >= c.sos_at),
            group_id=str(c.group_id) if c.group_id else None,
        ))
    return people


# ---------- allocation ----------

BURST_CELL_M = 1000          # help requests counted per ~1 km cell ...
BURST_WINDOW = timedelta(minutes=10)
BURST_MIN = 15               # ... this many in 10 min with no hazard zone there = "check"


def _flag_bursts(tasks, assessments, zones, people, now) -> None:
    """Never drop a help request. But a sudden burst of SOS from one small area that no hazard zone
    covers gets a note, so officials check it (prank, rumour, or a hazard nobody has drawn yet)."""
    from ..core.geo import grid_cell
    cells: dict = {}
    for p in people:
        if p.sos and p.last_location is not None and p.last_ping_at and now - p.last_ping_at <= BURST_WINDOW:
            k = grid_cell(p.last_location, BURST_CELL_M)
            cells[k] = cells.get(k, 0) + 1
    for t in tasks:
        k = grid_cell(t.location, BURST_CELL_M)
        if cells.get(k, 0) >= BURST_MIN and st.hazard_at(t.location, zones) is None:
            t.reasons.append(f"{cells[k]} help requests here in 10 min with no hazard zone: check (possible misuse, or draw the hazard)")


def unit_key(c: m.Citizen) -> str:
    return f"g:{c.group_id}" if c.group_id else f"c:{c.id}"


ALLOCATION_LOCK = 724_001   # any constant; shared by every API worker


def run_allocation(db: Session, em: m.Emergency) -> dict:
    # One allocation at a time: background rebalances and the "allocate now" button can
    # otherwise read the same state and both hand out the same free shelter places.
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": ALLOCATION_LOCK})
    zones = hazard_zones(db, em)
    people = {p.id: p for p in person_statuses(db, em, zones)}
    inside = checked_in(db, em)

    # Where each person is: their newest fix, else (no fix yet, e.g. the moment the emergency is
    # declared) the home pin they gave at registration with consent, if it is inside the boundary.
    # Tracking itself still starts only now; the home pin is what the citizen typed in themselves.
    area = _scope_test(em)
    members: dict[str, list[st.PersonStatus]] = defaultdict(list)
    where: dict[str, list] = defaultdict(list)
    for c in db.scalars(select(m.Citizen)).all():
        p = people.get(str(c.id))
        if p is None or c.id in inside or p.marked_safe:
            continue
        loc = p.last_location
        if loc is None and c.consent_at is not None and c.home_lat is not None and c.home_lon is not None \
                and area(c.home_lat, c.home_lon):
            loc = (c.home_lat, c.home_lon)
        if loc is None:
            continue
        members[unit_key(c)].append(p)
        where[unit_key(c)].append((loc, p.last_location is not None))

    units = []
    for key, ps in members.items():
        real = [x for x, fix in where[key] if fix]       # a member's real fix beats the others' home pins
        loc = centroid(real or [x for x, _ in where[key]])
        z = st.hazard_at(loc, zones)
        units.append(al.Unit(key, loc, len(ps), z.severity if z else 0.0))

    occupied: dict[int, int] = defaultdict(int)
    for _, sid in inside.items():
        occupied[sid] += 1
    shelters = []
    # Only shelters of THIS emergency's area (boundary + 3 km): Chennai's never take Bangalore's people.
    for s in db.scalars(select(m.Shelter).where(scope.within(m.Shelter.location, em))).all():
        loc = to_latlon(s.location)
        z = st.hazard_at(loc, zones)
        shelters.append(al.Shelter(str(s.id), loc, s.capacity, occupied[s.id], s.status == "open",
                                   z.severity if z else 0.0))

    existing = {a.unit_key: a for a in db.scalars(
        select(m.Assignment).where(m.Assignment.emergency_id == em.id)).all()}
    previous = {k: (str(a.shelter_id) if a.shelter_id else None) for k, a in existing.items()}
    marks = {k: (a.shelter_id, a.route_updated_at, a.notice_at) for k, a in existing.items()}
    blocks = route_blocks(db)
    blocked = [to_ring(b.area) for b in blocks]

    dist = routing.make_distance_fn([s.location for s in shelters if s.open], blocked,
                                    origins=[u.location for u in units],
                                    unsafe=[s.location for s in shelters if s.open and s.unsafe])
    result = al.rebalance(units, shelters, previous, dist)

    now = clock.now()
    rows = {}
    for key, a in result.assignments.items():
        row = existing.get(key) or m.Assignment(emergency_id=em.id, unit_key=key)
        row.shelter_id = int(a.shelter_id) if a.shelter_id else None
        row.distance_m = a.distance_m
        row.reason = a.reason
        row.updated_at = now
        db.add(row)
        rows[key] = row
    db.flush()
    routes = reroute.refresh(
        db, em, rows, {k: (int(v) if v else None) for k, v in previous.items()},
        {u.id: u.location for u in units}, {k: [int(p.id) for p in ps] for k, ps in members.items()},
        blocks, blocked, {int(s.id): s.hazard for s in shelters}, now)
    db.commit()
    # The people whose shelter, route or notice changed: only their phones need to look again.
    woken = sorted({int(p.id) for k, row in rows.items()
                    if marks.get(k) != (row.shelter_id, row.route_updated_at, row.notice_at)
                    for p in members.get(k, [])})
    return {
        "woken": woken,
        "routes": routes,
        "units": len(units),
        "people": sum(u.size for u in units),
        "unassigned": len(result.unassigned),
        "moved": result.changed,
        "load": {k: v + occupied[int(k)] for k, v in result.load.items()},
    }


def assignment_for(db: Session, em: m.Emergency, c: m.Citizen) -> Optional[m.Assignment]:
    return db.scalars(select(m.Assignment).where(m.Assignment.emergency_id == em.id,
                                                 m.Assignment.unit_key == unit_key(c))).first()


# ---------- pings & check-in ----------

def record_ping(db: Session, em: m.Emergency, c: m.Citizen, lat: float, lon: float,
                battery: Optional[int], sent_at: datetime, source: str, commit: bool = True) -> Optional[m.CheckIn]:
    db.add(m.Ping(citizen_id=c.id, emergency_id=em.id, location=point_wkt(lat, lon),
                  battery_pct=battery, source=source, sent_at=sent_at, received_at=clock.now()))
    ci = None
    a = assignment_for(db, em, c)
    if a and a.shelter_id:
        s = db.get(m.Shelter, a.shelter_id)
        already = db.scalars(select(m.CheckIn).where(m.CheckIn.emergency_id == em.id,
                                                     m.CheckIn.citizen_id == c.id)).first()
        if s and not already and haversine_m((lat, lon), to_latlon(s.location)) <= CHECKIN_RADIUS_M:
            ci = m.CheckIn(emergency_id=em.id, citizen_id=c.id, shelter_id=s.id, method="auto", at=sent_at)
            db.add(ci)
            db.flush()
            from . import rescue
            rescue.on_checkin(db, c)                  # arriving at a shelter confirms a rescue waiting for it
    if commit:
        db.commit()
    return ci


# ---------- rescue ----------

DETECTOR_LOCK = 724_002


def run_detector(db: Session, em: m.Emergency) -> dict:
    # One run at a time: the minute loop, an SOS ("detect soon"), a clock change and the button can
    # start together, and two runs that both see "no task for these people" both created one
    # (duplicate tasks, found by scripts/smoke_test.py on 20 Oct).
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": DETECTOR_LOCK})
    zones = hazard_zones(db, em)
    people = person_statuses(db, em, zones)
    now = clock.now()
    assessments = st.assess_all(people, zones, now)

    # People a team is handling are not re-clustered. People whose rescue was closed, dismissed or
    # cancelled are left alone until they are heard from again (a new fix or a new SOS): finishing a
    # task must not make the next run create it again.
    taken = set()
    for t in db.scalars(select(m.RescueTask).where(
            m.RescueTask.emergency_id == em.id, m.RescueTask.kind == "cluster",
            m.RescueTask.status.in_(rr.WITH_TEAM))).all():
        taken.update(str(x) for x in t.citizen_ids)
    # People in an evacuation check task (they did not leave after an order) are not put in a second
    # task; if one of them presses SOS, that task goes to the top of the queue instead.
    sos_now = {p.id for p in people if p.sos}
    for t in db.scalars(select(m.RescueTask).where(
            m.RescueTask.emergency_id == em.id, m.RescueTask.kind == "evac", m.RescueTask.status.in_(rr.ACTIVE))).all():
        ids = {str(x) for x in t.citizen_ids}
        taken.update(ids)
        if ids & sos_now and "SOS pressed" not in (t.reasons or []):
            t.reasons = ["SOS pressed"] + list(t.reasons or [])
            t.priority = max(t.priority or 0, 160.0)
            t.updated_at = now
    heard = {p.id: p.last_ping_at for p in people}
    finished = db.scalars(select(m.RescueTask).where(
        m.RescueTask.emergency_id == em.id, m.RescueTask.kind == "cluster", m.RescueTask.status.in_(rr.FINAL),
        m.RescueTask.closed_at.is_not(None), m.RescueTask.closed_at >= now - timedelta(hours=24))).all()
    if finished:
        sos_at = dict(db.execute(select(m.Citizen.id, m.Citizen.sos_at).where(
            m.Citizen.id.in_({x for t in finished for x in t.citizen_ids}))).all())
        for t in finished:
            for x in t.citizen_ids:
                h, s = heard.get(str(x)), sos_at.get(x)
                if (h is None or h <= t.closed_at) and (s is None or s <= t.closed_at):
                    taken.add(str(x))

    # Open (unclaimed) suggestions are recomputed each run, but a task that still holds
    # mostly the same people keeps its id, so the dashboard never loses a task under the
    # official's cursor. Open tasks that no longer match anything are removed.
    open_rows = {t.id: t for t in db.scalars(select(m.RescueTask).where(
        m.RescueTask.emergency_id == em.id, m.RescueTask.kind == "cluster", m.RescueTask.status == "open")).all()}

    pool = [p for p in people if p.id not in taken]
    tasks = st.cluster(pool, assessments)
    _flag_bursts(tasks, assessments, zones, people, now)
    matched = st.match_tasks({tid: {str(x) for x in t.citizen_ids} for tid, t in open_rows.items()},
                             [set(t.person_ids) for t in tasks])
    for i, t in enumerate(tasks):
        row = open_rows.pop(matched[i]) if i in matched else m.RescueTask(
            emergency_id=em.id, status="open", created_at=now)
        row.location = point_wkt(*t.location)
        row.citizen_ids = [int(x) for x in t.person_ids]
        row.priority, row.max_score = t.priority, t.max_score
        row.outage_area, row.reasons, row.updated_at = t.outage_area, t.reasons, now
        db.add(row)
    for row in open_rows.values():
        # Nobody in it is flagged any more. A task with a history (messages, a team, replies) is closed
        # with a note instead of deleted, so its thread and timeline are kept.
        if db.scalar(select(m.TaskEvent.id).where(m.TaskEvent.task_id == row.id).limit(1)) is not None:
            row.status, row.closed_at, row.updated_at = rr.CLOSED, now, now
            db.add(m.TaskEvent(task_id=row.id, at=now, actor="system", kind="resolved",
                               data={"reason": "no one in it is flagged any more"}))
        else:
            db.delete(row)
    _tag_presence(db, em, people, zones, now)
    sweeps = _zone_sweeps(db, em, people, zones, now)
    db.commit()

    counts = defaultdict(int)
    for a in assessments.values():
        counts[a.status] += 1
    return {"at": now.isoformat(), "tasks": len(tasks), "zone_sweeps": sweeps, "statuses": dict(counts)}


def _tag_presence(db: Session, em: m.Emergency, people: list[st.PersonStatus], zones: list[st.HazardZone], now) -> None:
    """Keep hazard_presence current: open a stay when a person's newest position is inside a zone,
    close it when it is not any more (the most severe zone counts)."""
    open_stays = {(p.citizen_id, p.hazard_zone_id): p for p in db.scalars(select(m.HazardPresence).where(
        m.HazardPresence.emergency_id == em.id, m.HazardPresence.left_at.is_(None))).all()}
    seen = set()
    for p in people:
        if p.last_location is None:
            continue
        z = st.hazard_at(p.last_location, zones)
        if z is None:
            continue
        key = (int(p.id), int(z.id))
        seen.add(key)
        row = open_stays.get(key)
        if row is None:
            db.add(m.HazardPresence(emergency_id=em.id, citizen_id=key[0], hazard_zone_id=key[1], severity=z.severity,
                                    entered_at=p.last_ping_at or now, last_seen_at=p.last_ping_at or now))
        else:
            row.severity, row.last_seen_at = z.severity, p.last_ping_at or now
    for key, row in open_stays.items():
        if key not in seen:
            row.left_at = now


def _zone_sweeps(db: Session, em: m.Emergency, people: list[st.PersonStatus], zones: list[st.HazardZone], now) -> int:
    """One rescue task per HIGH / SEVERE zone with people still inside (kind "zone"). A sweep a team
    already took keeps its people; an open one is refreshed, and removed once the zone is empty."""
    names = {str(z.id): (z.name if len(z.name.strip()) >= 4 else f'zone "{z.name.strip()}"' if z.name.strip() else "")
             for z in db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id)).all()}
    rows = {t.hazard_zone_id: t for t in db.scalars(select(m.RescueTask).where(
        m.RescueTask.emergency_id == em.id, m.RescueTask.kind == "zone",
        m.RescueTask.status.in_(rr.ACTIVE))).all()}
    found = st.zone_sweeps(people, zones, names)
    for s in found:
        row = rows.pop(int(s.zone_id), None)
        if row is None:
            row = m.RescueTask(emergency_id=em.id, kind="zone", hazard_zone_id=int(s.zone_id), status="open", created_at=now)
        row.location = point_wkt(*s.location)
        row.citizen_ids = [int(x) for x in s.person_ids]
        row.priority, row.max_score, row.teams = s.priority, round(s.severity * 100), s.teams
        row.outage_area, row.reasons, row.updated_at = False, s.reasons, now
        db.add(row)
    for row in rows.values():
        if row.status == "open":
            db.delete(row)                     # nobody inside any more
    return len(found)


def assessments_now(db: Session, em: m.Emergency) -> tuple[list[st.PersonStatus], dict[str, st.Assessment]]:
    """Everyone's status now. One dashboard poll asks for it 2-3 times (people map, KPIs) and every
    phone packet once, so the result is shared for 10 s, the same replay minute, and until the next
    published change (memo: one rebuild at a time, others get the previous result meanwhile)."""
    def build():
        zones = hazard_zones(db, em)
        people = person_statuses(db, em, zones)
        return people, st.assess_all(people, zones, clock.now())
    return memo.cached(f"assess:{em.id}", 10, build, tag=int(clock.now().timestamp()) // 60)


def reconciliation(db: Session, em: m.Emergency):
    _, assessments = assessments_now(db, em)
    citizens = db.scalars(select(m.Citizen)).all()
    inside = {str(cid) for cid in checked_in(db, em)}
    rec = reconcile(
        assessments,
        inside,
        {str(c.id): c.home_pincode or "unknown" for c in citizens},
        {str(c.id): str(c.group_id) for c in citizens if c.group_id},
    )
    tracked = set(assessments) | inside
    rec.households = len({f"g:{c.group_id}" if c.group_id else f"c:{c.id}" for c in citizens if str(c.id) in tracked})
    rec.outside_area = sum(1 for c in citizens if str(c.id) not in tracked)   # registered elsewhere: not part of it
    return rec
