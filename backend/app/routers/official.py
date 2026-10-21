"""Official / rescue-team dashboard API: emergencies, hazards, shelters, roads, operations."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from ..services.geom import to_shape
from shapely.geometry import Polygon as ShapelyPolygon
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.wire_explain import explain, explain_reply
from ..core import road_risk as rr
from ..core import roadblock as rb
from ..core import stranded as st
from ..core import wire
from ..core.geo import point_in_polygon
from ..config import settings
from ..db import get_db
from ..services import citizen_info, clock, dispatch, engine, live, memo, privacy, rescue, routing, scenario, scope
from ..core import rescue as rescue_rules
from ..services.geom import circle_wkt, point_wkt, polygon_wkt, to_geojson_line, to_geojson_polygon, to_latlon
from ..services.reroute import linestring_wkt
from .common import OFFICIAL, detect_in_background, rebalance_in_background
from .facilities import HOSPITAL_KINDS, SHELTER_KINDS, good_name, shelter_from
from .data import road_risks, zone_severities

router = APIRouter(prefix="/api", tags=["officials"])
log = logging.getLogger(__name__)

LatLonList = list[tuple[float, float]]   # [(lat, lon), ...]


# ---------- emergencies & hazards ----------

class CampIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    lat: float
    lon: float
    capacity: int = Field(default=200, gt=0)


class ShelterChoice(BaseModel):
    """The shelter step of declaring: what opens the moment the emergency is declared."""
    official: list[int] = []                 # fixed official shelters (standby -> open)
    facilities: list[int] = []               # directory buildings to open for this emergency
    camps: list[CampIn] = []                 # temporary relief camps


class EmergencyIn(BaseModel):
    name: str
    kind: str = "cyclone"
    zone: LatLonList = Field(min_length=3)
    scenario: Optional[str] = None          # core/scenarios.py id; default = the current mode
    shelters: Optional[ShelterChoice] = None


class HazardIn(BaseModel):
    name: str = Field(default="", max_length=80)
    kind: str = "flood"
    severity: float = Field(ge=0, le=1)
    area: LatLonList = Field(min_length=3)
    source: str = "official"
    blocks_routes: bool = False                    # OFF by default: zones never block routes unless switched on


@router.post("/emergencies", dependencies=OFFICIAL)
def declare(body: EmergencyIn, db: Session = Depends(get_db)):
    if body.scenario:
        scenario.enter_for_declare(db, body.scenario)
    for old in db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True))).all():
        old.active, old.ended_at = False, clock.now()
        privacy.schedule(old)
    em = m.Emergency(name=body.name, kind=body.kind, zone=polygon_wkt(body.zone), declared_at=clock.now(),
                     scenario=scenario.current())
    db.add(em)
    db.flush()
    opened = _open_chosen(db, em, body.shelters) if body.shelters else {"shelters": 0, "places": 0}
    texts = citizen_info.queue_emergency_sms(db, em)     # "S2E" alert for phones with no data (gateway outbox)
    db.commit()
    # Shelters are decided BEFORE the declaration goes out: allocate now (people with a home pin inside
    # the boundary), so a phone's first emergency update already carries its shelter and route.
    summary = None
    try:
        summary = engine.run_allocation(db, em)
    except Exception:
        log.exception("allocation at declaration failed")
        db.rollback()
    live.publish("emergency_declared", {"id": em.id, "name": em.name, "kind": em.kind, "sms": texts})
    if summary is not None:
        woken = summary.pop("woken", ())
        live.publish("allocation", {**summary, "reason": "emergency declared"}, wake=woken)
    return {"id": em.id, "sms_queued": texts, "shelters_opened": opened["shelters"], "places": opened["places"],
            "households_placed": (summary["units"] - summary["unassigned"]) if summary else 0,
            "households_unplaced": summary["unassigned"] if summary else 0}


def _open_chosen(db: Session, em: m.Emergency, choice: ShelterChoice) -> dict:
    """Open what the official picked in the shelter step (one transaction with the declaration)."""
    rows: list[m.Shelter] = []
    for s in db.scalars(select(m.Shelter).where(m.Shelter.id.in_(choice.official or [-1]))).all():
        if s.kind == "official":
            s.status = "open"
            rows.append(s)
    linked = {s.facility_id: s for s in db.scalars(select(m.Shelter).where(m.Shelter.facility_id.in_(choice.facilities or [-1]))).all()}
    for f in db.scalars(select(m.Facility).where(m.Facility.id.in_(choice.facilities or [-1]))).all():
        if f.kind in HOSPITAL_KINDS:
            continue                                   # hospitals are kept for patients, never shelters
        s = linked.get(f.id)
        if s is not None:                              # opened in an earlier emergency: reuse the row
            s.status = "open"
            if s.kind != "official":
                s.emergency_id = em.id
        else:
            s = shelter_from(f, em)
            db.add(s)
        rows.append(s)
    for c in choice.camps:
        s = m.Shelter(name=c.name, address=c.name, location=point_wkt(c.lat, c.lon), capacity=c.capacity,
                      supplies={}, kind="camp", status="open", emergency_id=em.id)
        db.add(s)
        rows.append(s)
    db.flush()
    return {"shelters": len(rows), "places": sum(s.capacity for s in rows)}


class PlanPreviewIn(BaseModel):
    zone: LatLonList = Field(min_length=3)


@router.post("/ops/shelter-plan/preview", dependencies=OFFICIAL)
def shelter_plan_preview(body: PlanPreviewIn, db: Session = Depends(get_db)):
    """The shelter step of declaring, before anything is saved: for a DRAWN boundary, the official
    shelters within scope, the best buildings inside it, and who is registered there (home pin)."""
    geom = func.ST_GeomFromEWKT(polygon_wkt(body.zone))
    near = func.ST_DWithin(func.Geography(m.Shelter.location), func.Geography(geom), scope.SCOPE_M)
    official = []
    for s in db.scalars(select(m.Shelter).where(m.Shelter.kind == "official", m.Shelter.status != "closed", near)
                        .order_by(m.Shelter.capacity.desc())).all():
        la, lo = to_latlon(s.location)
        official.append({"id": s.id, "name": s.name, "capacity": s.capacity, "status": s.status, "pincode": s.pincode,
                         "lat": round(la, 5), "lon": round(lo, 5)})
    taken = {fid for fid, st_ in db.execute(select(m.Shelter.facility_id, m.Shelter.status)
                                            .where(m.Shelter.facility_id.is_not(None))).all() if st_ != "closed"}
    candidates = []
    for f in db.scalars(select(m.Facility).where(func.ST_Within(m.Facility.location, geom), m.Facility.kind.in_(SHELTER_KINDS))
                        .order_by(m.Facility.designated.desc(), m.Facility.capacity.desc().nulls_last()).limit(400)).all():
        if f.id in taken:
            continue
        la, lo = to_latlon(f.location)
        candidates.append({"id": f.id, "name": f.name, "kind": f.kind, "capacity": max(f.capacity or 200, 20),
                           "designated": f.designated, "lat": round(la, 5), "lon": round(lo, 5),
                           "suggested": f.designated or good_name(f.name)})
    candidates.sort(key=lambda c: (not c["suggested"], -c["capacity"]))
    ring = [(lat, lon) for lat, lon in body.zone]
    homes = [c for c in db.scalars(select(m.Citizen).where(m.Citizen.consent_at.is_not(None), m.Citizen.home_lat.is_not(None))).all()
             if point_in_polygon((c.home_lat, c.home_lon), ring)]
    return {"area_km2": round(_area_km2(body.zone), 2), "official": official, "candidates": candidates,
            "registered": {"people": len(homes), "households": len({engine.unit_key(c) for c in homes})}}


@router.post("/emergencies/{eid}/end", dependencies=OFFICIAL)
def end_emergency(eid: int, db: Session = Depends(get_db)):
    em = db.get(m.Emergency, eid)
    if not em:
        raise HTTPException(404)
    em.active, em.ended_at = False, clock.now()
    privacy.schedule(em)                           # its location data is deleted after the retention time
    # Alerts for this emergency that the gateway has not sent yet must never go out after it ended.
    expired = 0
    for o in db.scalars(select(m.SmsOutbox).where(m.SmsOutbox.status.in_(("queued", "sending")))).all():
        if o.body.startswith(wire.SMS_EMERGENCY_PREFIX):
            try:
                stale = wire.parse_emergency_sms(o.body).emergency_id == eid
            except wire.WireError:
                stale = False
        else:
            stale = o.body.startswith("EMERGENCY: ") and em.name in o.body
        if stale:
            o.status = "expired"
            expired += 1
    told = citizen_info.queue_end_sms(db, em)     # phones on SMS only leave emergency mode
    # A real (live) emergency is over: fixed shelters go back to standby, buildings and camps close.
    # Archive replays are only paused by switching scenarios, never ended this way.
    reset = 0
    if em.scenario in (None, "live") and em.zone is not None:
        for s in db.scalars(select(m.Shelter).where(m.Shelter.status == "open", scope.within(m.Shelter.location, em))).all():
            s.status = "standby" if s.kind == "official" else "closed"
            reset += 1
    db.commit()
    live.publish("emergency_ended", {"id": eid})
    return {"ok": True, "sms_expired": expired, "shelters_reset": reset, "sms_over": told}


@router.get("/emergencies/active")
def get_active(db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    if not em:
        return None
    return {"id": em.id, "name": em.name, "kind": em.kind, "declared_at": em.declared_at, "scenario": em.scenario,
            "zone": to_geojson_polygon(em.zone)}


@router.post("/hazards", dependencies=OFFICIAL)
def add_hazard(body: HazardIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    if not em:
        raise HTTPException(409, "declare an emergency first")
    z = m.HazardZone(emergency_id=em.id, name=body.name, kind=body.kind, severity=body.severity,
                     area=polygon_wkt(body.area), source=body.source, updated_at=clock.now(), blocks_routes=body.blocks_routes)
    db.add(z)
    db.commit()
    live.publish("hazard", {"id": z.id})
    bg.add_task(rebalance_in_background, "hazard zone added")
    bg.add_task(detect_in_background)          # zone sweeps + who is inside, now
    return {"id": z.id}


@router.get("/hazards")
def list_hazards(db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    if not em:
        return []
    # people_inside: open stays in hazard_presence (kept by the detector run, every few minutes)
    inside = dict(db.execute(select(m.HazardPresence.hazard_zone_id, func.count()).where(
        m.HazardPresence.emergency_id == em.id, m.HazardPresence.left_at.is_(None)).group_by(m.HazardPresence.hazard_zone_id)).all())
    return [{"id": z.id, "name": z.name, "kind": z.kind, "severity": z.severity, "source": z.source,
             "blocks_routes": z.blocks_routes, "area": to_geojson_polygon(z.area), "people_inside": inside.get(z.id, 0)}
            for z in db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id)).all()]


@router.delete("/hazards/{hid}", dependencies=OFFICIAL)
def delete_hazard(hid: int, bg: BackgroundTasks, db: Session = Depends(get_db)):
    z = db.get(m.HazardZone, hid)
    if z:
        db.delete(z)
        db.commit()
        live.publish("hazard", {"id": hid, "deleted": True})
        bg.add_task(rebalance_in_background, "hazard zone removed")
        bg.add_task(detect_in_background)          # zone sweeps + who is inside, now
    return {"ok": True}


class HazardPatch(BaseModel):
    name: Optional[str] = Field(default=None, max_length=80)
    severity: Optional[float] = Field(default=None, ge=0, le=1)
    area: Optional[LatLonList] = Field(default=None, min_length=3)   # reshaped with the editor
    blocks_routes: Optional[bool] = None


@router.patch("/hazards/{hid}", dependencies=OFFICIAL)
def update_hazard(hid: int, body: HazardPatch, bg: BackgroundTasks, db: Session = Depends(get_db)):
    z = db.get(m.HazardZone, hid)
    if not z:
        raise HTTPException(404)
    changes = body.model_dump(exclude_none=True)
    for f, v in changes.items():
        setattr(z, f, polygon_wkt(v) if f == "area" else v)
    if "severity" in changes:
        z.source = "official"
    z.updated_at = clock.now()
    db.commit()
    live.publish("hazard", {"id": z.id})
    if {"severity", "area", "blocks_routes"} & changes.keys():
        bg.add_task(rebalance_in_background, f"hazard {z.name} severity changed")
        bg.add_task(detect_in_background)
    return {"ok": True}


class AreaIn(BaseModel):
    area: LatLonList = Field(min_length=3)


@router.post("/hazards/preview")
def preview_zone(body: AreaIn, db: Session = Depends(get_db)):
    """Before saving a zone (or switching on "block routes"): whose assigned route crosses it,
    and which open shelters are inside it."""
    em = _need_emergency(db)
    poly = ShapelyPolygon([(lon, lat) for lat, lon in body.area])
    if not poly.is_valid:
        poly = poly.buffer(0)
    people = {k: len(v) for k, v in _unit_people(db).items()}
    hit = [a for a in db.scalars(select(m.Assignment).where(m.Assignment.emergency_id == em.id, m.Assignment.route.is_not(None))).all()
           if to_shape(a.route).intersects(poly)]
    inside = [s.name for s in db.scalars(select(m.Shelter).where(m.Shelter.status == "open")).all()
              if poly.contains(to_shape(s.location))]
    return {"households": len(hit), "people": sum(people.get(a.unit_key, 1) for a in hit),
            "shelters_inside": inside, "area_km2": round(_area_km2(body.area), 2)}


def _area_km2(ring: LatLonList) -> float:
    import math
    lat0 = sum(p[0] for p in ring) / len(ring)
    kx, ky = 111.32 * math.cos(math.radians(lat0)), 111.32
    pts = [(lon * kx, lat * ky) for lat, lon in ring] + [(ring[0][1] * kx, ring[0][0] * ky)]
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:]))) / 2


class ZoneIn(BaseModel):
    zone: LatLonList = Field(min_length=3)


@router.patch("/emergencies/{eid}", dependencies=OFFICIAL)
def reshape_emergency(eid: int, body: ZoneIn, db: Session = Depends(get_db)):
    """Redraw the emergency boundary (location tracking applies inside it)."""
    em = db.get(m.Emergency, eid)
    if not em:
        raise HTTPException(404)
    em.zone = polygon_wkt(body.zone)
    db.commit()
    live.publish("emergency_declared", {"id": em.id})
    return {"ok": True}


@router.post("/hazards/apply-suggested-severity", dependencies=OFFICIAL)
def apply_suggested_severity(bg: BackgroundTasks, db: Session = Depends(get_db)):
    """Write the live weather/river severity (the "suggested" score) into every hazard zone.

    Severity is never changed automatically: officials stay in control and press this button.
    """
    em = _need_emergency(db)
    suggested = zone_severities(db, em, clock.now())
    if not suggested:
        raise HTTPException(409, "no weather data at the replay time, or no hazard zones")
    changes = []
    for z in suggested:
        row = db.get(m.HazardZone, z["hazard_zone_id"])
        old = row.severity
        row.severity, row.source, row.updated_at = z["score"], "model", clock.now()
        changes.append({"id": row.id, "name": row.name, "old": round(old, 3), "new": z["score"],
                        "level": z["level"], "reasons": z["reasons"]})
    db.commit()
    live.publish("hazard", {"applied": len(changes)})
    bg.add_task(rebalance_in_background, "suggested severity applied")
    bg.add_task(detect_in_background)
    return {"at": clock.now(), "zones": changes}


# ---------- shelters ----------

class ShelterIn(BaseModel):
    name: str
    lat: float
    lon: float
    capacity: int = Field(gt=0)
    address: str = ""
    pincode: Optional[str] = None
    contact_phone: Optional[str] = None
    supplies: dict = {}
    # A shelter added on the map during an emergency is a temporary relief camp unless said otherwise;
    # an official (fixed, pre-identified) shelter waits in standby until an emergency needs it.
    kind: str = Field(default="camp", pattern="^(official|building|camp)$")
    status: str = Field(default="open", pattern="^(open|standby|closed)$")
    facility_id: Optional[int] = None


SUPPLY_LEVEL = "^(ok|low|out|unknown)$"


class Supplies(BaseModel):
    """Supply status an official keeps up to date (e.g. from the shelter in-charge's phone calls)."""
    food: str = Field(default="unknown", pattern=SUPPLY_LEVEL)
    water: str = Field(default="unknown", pattern=SUPPLY_LEVEL)
    medical: str = Field(default="unknown", pattern=SUPPLY_LEVEL)
    power: str = Field(default="unknown", pattern=SUPPLY_LEVEL)
    notes: str = Field(default="", max_length=300)


class ShelterPatch(BaseModel):
    status: Optional[str] = Field(default=None, pattern="^(open|standby|closed)$")
    capacity: Optional[int] = Field(default=None, gt=0)
    supplies: Optional[Supplies] = None
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)


NEEDS = ("elderly", "disabled", "pregnant")


def _add_needs(total: dict, needs) -> None:
    for k, v in zip(NEEDS, needs):
        total[k] = total.get(k, 0) + (v or 0)


@router.get("/shelters")
def list_shelters(db: Session = Depends(get_db)):
    """Shelters with live load. `needs` counts elderly / disabled / pregnant people assigned to and
    checked in at each shelter: recorded for supplies and aftermath care, never used for allocation.
    `hazard` is the severity of the hazard zone the shelter sits in (0 = none)."""
    em = engine.active_emergency(db)
    inside: dict[int, int] = {}
    assigned: dict[int, int] = {}
    needs_in: dict[int, dict] = {}
    needs_assigned: dict[int, dict] = {}
    zones = []
    if em:
        zones = engine.hazard_zones(db, em)
        people = {cid: (gid, tuple(needs)) for cid, gid, *needs in db.execute(
            select(m.Citizen.id, m.Citizen.group_id, *(getattr(m.Citizen, k) for k in NEEDS))).all()}
        by_group: dict[int, list[tuple]] = {}
        for gid, needs in people.values():
            if gid:
                by_group.setdefault(gid, []).append(needs)
        for cid, sid in engine.checked_in(db, em).items():
            inside[sid] = inside.get(sid, 0) + 1
            _add_needs(needs_in.setdefault(sid, {}), people[cid][1])
        for a in db.scalars(select(m.Assignment).where(m.Assignment.emergency_id == em.id,
                                                       m.Assignment.shelter_id.is_not(None))).all():
            kind, _, ident = a.unit_key.partition(":")
            if kind == "g":
                members = by_group.get(int(ident), [])
            else:
                members = [people[int(ident)][1]] if int(ident) in people else []
            assigned[a.shelter_id] = assigned.get(a.shelter_id, 0) + max(len(members), 1)
            for n in members:
                _add_needs(needs_assigned.setdefault(a.shelter_id, {}), n)
    out = []
    in_scope = scope.shelter_ids(db, em)              # None = no emergency boundary: everything counts
    for s in db.scalars(select(m.Shelter).order_by(m.Shelter.id)).all():
        lat, lon = to_latlon(s.location)
        z = st.hazard_at((lat, lon), zones)
        empty = dict.fromkeys(NEEDS, 0)
        out.append({"id": s.id, "name": s.name, "address": s.address, "pincode": s.pincode, "lat": lat, "lon": lon,
                    "capacity": s.capacity, "status": s.status, "contact_phone": s.contact_phone,
                    "kind": s.kind, "emergency_id": s.emergency_id, "facility_id": s.facility_id,
                    "in_scope": in_scope is None or s.id in in_scope,
                    "supplies": s.supplies or {}, "checked_in": inside.get(s.id, 0), "assigned": assigned.get(s.id, 0),
                    "hazard": round(z.severity, 2) if z else 0.0,
                    "needs": {"assigned": {**empty, **needs_assigned.get(s.id, {})},
                              "checked_in": {**empty, **needs_in.get(s.id, {})}}})
    return out


@router.post("/shelters", dependencies=OFFICIAL)
def create_shelter(body: ShelterIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    s = m.Shelter(name=body.name, location=point_wkt(body.lat, body.lon), capacity=body.capacity,
                  address=body.address, pincode=body.pincode, contact_phone=body.contact_phone,
                  supplies=body.supplies, kind=body.kind, status=body.status, facility_id=body.facility_id,
                  emergency_id=em.id if em is not None and body.kind != "official" else None)
    db.add(s)
    db.commit()
    live.publish("shelter", {"id": s.id})
    if s.status == "open":
        bg.add_task(rebalance_in_background, f"shelter {s.name} added")
    return {"id": s.id, "kind": s.kind, "status": s.status}


@router.delete("/shelters/{sid}", dependencies=OFFICIAL)
def delete_shelter(sid: int, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """Undo a building or camp opened by mistake. Refused once anyone has checked in there, and for
    official shelters (those go back to standby instead)."""
    s = db.get(m.Shelter, sid)
    if not s:
        raise HTTPException(404)
    if s.kind == "official":
        raise HTTPException(409, "official shelters are not deleted: set them to standby")
    if db.scalar(select(func.count()).select_from(m.CheckIn).where(m.CheckIn.shelter_id == sid)):
        raise HTTPException(409, "people have checked in here: close it instead")
    for a in db.scalars(select(m.Assignment).where(m.Assignment.shelter_id == sid)).all():
        a.shelter_id = None                    # re-placed by the rebalance below
    db.flush()
    db.delete(s)
    db.commit()
    live.publish("shelter", {"id": sid, "deleted": True})
    bg.add_task(rebalance_in_background, f"shelter {sid} removed")
    return {"ok": True}


@router.post("/shelters/open-official", dependencies=OFFICIAL)
def open_official(bg: BackgroundTasks, db: Session = Depends(get_db)):
    """One click: open every standby official shelter inside the active emergency's area."""
    em = _need_emergency(db)
    rows = db.scalars(select(m.Shelter).where(m.Shelter.kind == "official", m.Shelter.status == "standby",
                                              scope.within(m.Shelter.location, em))).all()
    for s in rows:
        s.status = "open"
    db.commit()
    if rows:
        live.publish("shelter", {"opened": len(rows)})
        bg.add_task(rebalance_in_background, f"{len(rows)} official shelters opened")
    return {"opened": len(rows), "places": sum(s.capacity for s in rows)}


@router.get("/ops/shelter-plan")
def shelter_plan(db: Session = Depends(get_db)):
    """The shelter step after declaring: official shelters in the area (with their switch state) and
    coverage: people tracked, placed, not placed and farther than 2 km from their shelter."""
    em = _need_emergency(db)
    rows = db.scalars(select(m.Shelter).where(scope.within(m.Shelter.location, em)).order_by(m.Shelter.kind, m.Shelter.name)).all()
    official = []
    for s in rows:
        if s.kind != "official":
            continue
        la, lo = to_latlon(s.location)
        official.append({"id": s.id, "name": s.name, "capacity": s.capacity, "status": s.status,
                         "lat": round(la, 5), "lon": round(lo, 5), "pincode": s.pincode})
    open_rows = [s for s in rows if s.status == "open"]
    by_kind = {k: sum(1 for s in open_rows if s.kind == k) for k in ("official", "building", "camp")}
    people, _ = engine.assessments_now(db, em)
    tracked = sum(1 for p in people if p.last_location is not None)
    placed = unplaced = far = 0
    for a in db.scalars(select(m.Assignment).where(m.Assignment.emergency_id == em.id)).all():
        if a.shelter_id is None:
            unplaced += 1
        else:
            placed += 1
            if (a.route_m or a.distance_m or 0) > 2000:
                far += 1
    return {"emergency_id": em.id, "official": official,
            "open": {"shelters": len(open_rows), "places": sum(s.capacity for s in open_rows), "by_kind": by_kind},
            "people": {"tracked": tracked, "households_placed": placed, "households_unplaced": unplaced,
                       "households_far_2km": far}}


@router.patch("/shelters/{sid}", dependencies=OFFICIAL)
def update_shelter(sid: int, body: ShelterPatch, bg: BackgroundTasks, db: Session = Depends(get_db)):
    s = db.get(m.Shelter, sid)
    if not s:
        raise HTTPException(404)
    changes = body.model_dump(exclude_none=True)
    if "supplies" in changes:
        changes["supplies"] = {**(s.supplies or {}), **changes["supplies"], "updated_at": clock.now().isoformat()}
    for f, v in changes.items():
        setattr(s, f, v)
    db.commit()
    live.publish("shelter", {"id": s.id, "status": s.status})
    if {"status", "capacity"} & changes.keys():           # a supply update moves nobody
        bg.add_task(rebalance_in_background, f"shelter {s.name} updated")
    return {"ok": True}


# ---------- roads ----------

CAUSE = "^(flooding|landslide|tree_fall|bridge_down|debris|accident|other)$"


class RoadBlockIn(BaseModel):
    line: Optional[LatLonList] = None              # the road stretch clicked on the map (preferred), or ...
    area: Optional[LatLonList] = None              # ... a drawn polygon, or ...
    lat: Optional[float] = None                    # ... a point plus radius (sensors, survivor reports)
    lon: Optional[float] = None
    radius_m: float = 50
    half_width_m: float = Field(default=rb.HALF_WIDTH_M, ge=2, le=60)
    trim_m: float = Field(default=rb.TRIM_M, ge=0, le=50)
    status: str = Field(default="blocked", pattern="^(blocked|flooded|risky)$")
    source: str = Field(default="official", pattern="^(official|sensor|ai|report)$")
    cause: Optional[str] = Field(default=None, pattern=CAUSE)
    road_name: Optional[str] = Field(default=None, max_length=120)
    edge_id: Optional[int] = None
    note: str = ""


class StretchIn(BaseModel):
    from_lat: float
    from_lon: float
    to_lat: float
    to_lon: float
    status: str = Field(default="blocked", pattern="^(blocked|flooded|risky)$")
    cause: Optional[str] = Field(default=None, pattern=CAUSE)
    note: str = ""


@router.get("/roads")
def list_roads(include_cleared: bool = False, db: Session = Depends(get_db)):
    # Only the active emergency's area: Chennai's blocks do not belong on a Bangalore map.
    q = select(m.RoadBlock).where(scope.within(m.RoadBlock.area, engine.active_emergency(db)))
    if not include_cleared:
        q = q.where(m.RoadBlock.status != "cleared")
    return [{"id": r.id, "status": r.status, "source": r.source, "note": r.note, "updated_at": r.updated_at,
             "ref": r.ref, "cause": r.cause, "road_name": r.road_name,
             "line": to_geojson_line(r.line) if r.line is not None else None,
             "area": to_geojson_polygon(r.area)} for r in db.scalars(q).all()]


# ---------- AI road flood risk ----------

def _active_risk_blocks(db: Session) -> dict[str, m.RoadBlock]:
    rows = db.scalars(select(m.RoadBlock).where(m.RoadBlock.ref.like("risk:%"),
                                                 m.RoadBlock.status != "cleared")).all()
    return {r.ref.split(":", 1)[1]: r for r in rows}


@router.get("/roads/risk")
def road_risk(db: Session = Depends(get_db)):
    """Explainable flood risk for key Chennai roads at the replay clock's now (see core/road_risk.py)."""
    now = clock.now()
    blocks = _active_risk_blocks(db)
    out = []
    for c, r, cell in road_risks(db, now):
        out.append({"id": c.id, "name": c.name, "area": c.area, "elevation_m": c.elevation_m,
                    "line": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in c.points]},
                    "score": r.score, "level": r.level, "hazard": r.hazard, "susceptibility": r.susceptibility,
                    "components": r.components, "reasons": r.reasons, "weather_cell": cell["name"] if cell else None,
                    "block_id": blocks[c.id].id if c.id in blocks else None})
    out.sort(key=lambda x: -x["score"])
    return {"now": now, "hazard_weights": rr.HAZARD_WEIGHTS, "susceptibility_weights": rr.SUSCEPTIBILITY_WEIGHTS,
            "corridors": out}


def _block_corridor(db: Session, c: rr.Corridor, r: rr.RoadRisk) -> m.RoadBlock:
    note = f"AI road risk {r.level} ({r.score:.2f}): {c.name}. " + "; ".join(r.reasons[:3])
    row = m.RoadBlock(area=polygon_wkt(rr.buffer_line(c.points)), status="flooded", source="ai",
                      note=note[:200], ref=f"risk:{c.id}", created_at=clock.now(), updated_at=clock.now())
    db.add(row)
    db.flush()
    return row


@router.post("/roads/risk/block-high", dependencies=OFFICIAL)
def block_high_risk(bg: BackgroundTasks, db: Session = Depends(get_db)):
    """One click: every road the model rates HIGH or SEVERE right now becomes a flooded road."""
    existing = _active_risk_blocks(db)
    made, skipped = [], []
    for c, r, _ in road_risks(db, clock.now()):
        if r.level not in ("HIGH", "SEVERE"):
            continue
        if c.id in existing:
            skipped.append(c.id)
        else:
            made.append({"corridor": c.id, "id": _block_corridor(db, c, r).id})
    db.commit()
    if made:
        live.publish("road", {"ids": [x["id"] for x in made], "source": "ai"})
        bg.add_task(rebalance_in_background, f"AI road risk: {len(made)} roads blocked")
    return {"blocked": made, "already_blocked": skipped}


@router.post("/roads/risk/{cid}/block", dependencies=OFFICIAL)
def block_risk_corridor(cid: str, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """Turn one AI-rated road into an active flooded road that routing avoids."""
    if cid not in rr.BY_ID:
        raise HTTPException(404, "unknown road corridor")
    existing = _active_risk_blocks(db).get(cid)
    if existing:
        return {"id": existing.id, "already": True}
    hit = next((x for x in road_risks(db, clock.now()) if x[0].id == cid), None)
    if hit is None:
        raise HTTPException(409, "this road is not rated in the current scenario")
    c, r, _ = hit
    row = _block_corridor(db, c, r)
    db.commit()
    live.publish("road", {"id": row.id, "status": row.status, "source": "ai"})
    bg.add_task(rebalance_in_background, f"AI road risk: {c.name} blocked")
    return {"id": row.id, "already": False}


@router.post("/roads", dependencies=OFFICIAL)
def block_road(body: RoadBlockIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """Block a road. Preferred: `line` = the exact road stretch clicked on the map; only that stretch
    (a narrow strip, trimmed back from the junctions) is avoided, so crossing roads stay open."""
    line = None
    if body.line and len(body.line) >= 2:
        geom, line = polygon_wkt(rb.block_polygon(body.line, body.half_width_m, body.trim_m)), linestring_wkt(body.line)
    elif body.area and len(body.area) >= 3:
        geom = polygon_wkt(body.area)
    elif body.lat is not None and body.lon is not None:
        geom = circle_wkt(body.lat, body.lon, body.radius_m)
    else:
        raise HTTPException(422, "give a road line, an area polygon or lat/lon")
    return _save_block(db, bg, geom, line, body.status, body.source, body.cause, body.road_name, body.edge_id, body.note)


def _save_block(db: Session, bg: BackgroundTasks, geom: str, line: Optional[str], status: str, source: str,
                cause: Optional[str], road_name: Optional[str], edge_id: Optional[int], note: str) -> dict:
    r = m.RoadBlock(area=geom, line=line, status=status, source=source, cause=cause, road_name=road_name,
                    edge_id=edge_id, note=note or (rb.block_reason(road_name, status, cause) if road_name else ""),
                    created_at=clock.now(), updated_at=clock.now())
    db.add(r)
    db.commit()
    live.publish("road", {"id": r.id, "status": r.status, "source": r.source})
    if r.status in ("blocked", "flooded"):
        bg.add_task(rebalance_in_background, f"road blocked: {road_name or r.id}")
    return {"id": r.id, "road_name": road_name}


@router.post("/roads/stretch", dependencies=OFFICIAL)
def block_stretch(body: StretchIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """Two clicks on the same road: block the road between them, following the road (not a straight line)."""
    r = routing.route((body.from_lat, body.from_lon), (body.to_lat, body.to_lon), [], "car")
    if r is None or r.get("fallback") or len(r["points"]) < 2:
        raise HTTPException(409, "no road found between the two points")
    if r["distance_m"] > 5000:
        raise HTTPException(422, "stretch longer than 5 km: block it in parts")
    name = rb.main_street(r.get("streets") or [])
    geom = polygon_wkt(rb.block_polygon(r["points"], rb.HALF_WIDTH_M, 0))   # the clicked ends are mid-road: no trim
    return {**_save_block(db, bg, geom, linestring_wkt(r["points"]), body.status, "official", body.cause, name, None,
                          body.note), "length_m": round(r["distance_m"])}


@router.get("/roads/tiles/{z}/{x}/{y}.mvt")
def road_tiles(z: int, x: int, y: int):
    """The routing graph's own roads as vector tiles (GraphHopper /mvt): what the map lets officials click."""
    if z < 12 or not settings.graphhopper_url:
        return Response(status_code=204)
    try:
        r = routing._http().get(f"/mvt/{z}/{x}/{y}.mvt", params=[("details", "road_class"), ("details", "street_name")])
    except Exception:
        return Response(status_code=204)
    if r.status_code != 200:
        return Response(status_code=204)
    return Response(r.content, media_type="application/x-protobuf", headers={"Cache-Control": "public, max-age=3600"})


@router.get("/route")
def safe_route(from_lat: float, from_lon: float, to_lat: float, to_lon: float,
               profile: str = Query("car", pattern="^(car|foot)$"), db: Session = Depends(get_db)):
    """Safe route avoiding every blocked/flooded road, e.g. a rescue team to a task."""
    r = routing.route((from_lat, from_lon), (to_lat, to_lon), engine.blocked_areas(db), profile)
    if r is None:
        raise HTTPException(409, "no safe route: every way in is blocked")
    return r


@router.patch("/roads/{rid}", dependencies=OFFICIAL)
def update_road(rid: int, status: str, bg: BackgroundTasks, db: Session = Depends(get_db)):
    if status not in ("blocked", "flooded", "risky", "cleared"):
        raise HTTPException(422, "bad status")
    r = db.get(m.RoadBlock, rid)
    if not r:
        raise HTTPException(404)
    r.status, r.updated_at = status, clock.now()
    db.commit()
    live.publish("road", {"id": r.id, "status": r.status})
    bg.add_task(rebalance_in_background, f"road {rid} {status}")
    return {"ok": True}


# ---------- operations ----------

class TaskPatch(BaseModel):
    """Notes only: status changes go through POST /ops/rescue-tasks/{id}/act (routers/rescue.py),
    so every change follows the rescue rules and the people are told."""
    notes: Optional[str] = None


def _need_emergency(db: Session) -> m.Emergency:
    em = engine.active_emergency(db)
    if not em:
        raise HTTPException(409, "no active emergency")
    return em


@router.post("/ops/allocate", dependencies=OFFICIAL)
def allocate_now(db: Session = Depends(get_db)):
    summary = engine.run_allocation(db, _need_emergency(db))
    live.publish("allocation", summary, wake=summary.pop("woken", ()))
    return summary


@router.post("/ops/detect", dependencies=OFFICIAL)
def detect_now(db: Session = Depends(get_db)):
    summary = engine.run_detector(db, _need_emergency(db))
    live.publish("rescue", summary)
    return summary


@router.get("/ops/rescue-tasks", dependencies=OFFICIAL)
def rescue_tasks(include_done: bool = False, db: Session = Depends(get_db)):
    em = _need_emergency(db)
    q = select(m.RescueTask).where(m.RescueTask.emergency_id == em.id)
    if not include_done:
        # active tasks, plus the ones finished in the last hour (the dashboard shows how they ended)
        q = q.where(m.RescueTask.status.in_(rescue_rules.ACTIVE) | (m.RescueTask.closed_at >= clock.now() - timedelta(hours=1)))
    info = {cid: (name, phone, gid) for cid, name, phone, gid in db.execute(
        select(m.Citizen.id, m.Citizen.name, m.Citizen.phone, m.Citizen.group_id)).all()}
    out = []
    now = clock.now()
    teams = {x.id: x for x in db.scalars(select(m.Team)).all()}
    unread = dict(db.execute(select(m.Message.task_id, func.count()).where(m.Message.task_id.is_not(None),
                                                                            m.Message.sender != "cc")
                             .group_by(m.Message.task_id)).all())
    rows = db.scalars(q).all()
    times = dispatch.clocks(db, [t.id for t in rows])
    for t in rows:
        lat, lon = to_latlon(t.location)
        waited = (now - t.created_at).total_seconds() / 60 if t.created_at else 0
        boost = dispatch.age_boost(waited) if t.status == rescue_rules.OPEN else 0
        units = {f"g:{info[c][2]}" if c in info and info[c][2] else f"c:{c}" for c in t.citizen_ids}
        tm = teams.get(t.team_id)
        out.append({"id": t.id, "lat": lat, "lon": lon, "priority": round((t.priority or 0) + (t.priority_boost or 0) + boost, 1),
                    "age_boost": round(boost, 1), "created_at": t.created_at,
                    "assigned_at": times[t.id].get("assigned_at"), "progress_at": times[t.id].get("progress_at"),
                    # minutes, on the replay clock: waiting since the task appeared / since the last team update
                    "waited_min": round(waited), "since_update_min": round((now - max(
                        x for x in (times[t.id].get("progress_at"), times[t.id].get("assigned_at"), t.created_at) if x)).total_seconds() / 60)
                    if t.created_at else None,
                    "max_score": t.max_score,
                    "households": len(units),
                    "people": [{"id": c, "name": info.get(c, (None,))[0], "phone": info.get(c, (None, None))[1]}
                               for c in t.citizen_ids],
                    "outage_area": t.outage_area, "reasons": t.reasons, "status": t.status, "team": t.team,
                    "notes": t.notes, "updated_at": t.updated_at,
                    "kind": t.kind, "hazard_zone_id": t.hazard_zone_id, "teams": t.teams,
                    "team_id": t.team_id, "team_info": {"id": tm.id, "name": tm.name, "kind": tm.kind} if tm else None,
                    "question": t.question, "question_deadline": t.question_deadline,
                    "dismiss_allowed": rescue_rules.dismiss_allowed(rescue.view(t), clock.now()),
                    "reply": {"kind": t.reply, "reason": t.reply_reason, "people_left": t.reply_people, "at": t.reply_at}
                    if t.reply else None, "rescued_count": t.rescued_count, "dropoff_shelter_id": t.dropoff_shelter_id,
                    "dismiss_reason": t.dismiss_reason, "closed_at": t.closed_at, "reopened": t.reopened,
                    "messages": unread.get(t.id, 0)})
    out.sort(key=lambda x: -x["priority"])
    return out


@router.patch("/ops/rescue-tasks/{tid}", dependencies=OFFICIAL)
def update_task(tid: int, body: TaskPatch, db: Session = Depends(get_db)):
    t = db.get(m.RescueTask, tid)
    if not t:
        raise HTTPException(404)
    for f, v in body.model_dump(exclude_none=True).items():
        setattr(t, f, v)
    t.updated_at = clock.now()
    db.commit()
    live.publish("rescue_task", {"id": t.id, "status": t.status, "team": t.team})
    return {"ok": True}


@router.get("/ops/people", dependencies=OFFICIAL)
def people_map(db: Session = Depends(get_db)):
    """Every tracked person's last position and status, for the live map."""
    em = _need_emergency(db)
    people, assess = engine.assessments_now(db, em)
    return [{"id": int(p.id), "lat": p.last_location[0], "lon": p.last_location[1],
             "status": assess[p.id].status, "score": assess[p.id].score, "reasons": assess[p.id].reasons,
             "last_ping_at": p.last_ping_at, "battery": p.battery_pct}
            for p in people if p.last_location is not None]


@router.get("/ops/sos-callbacks", dependencies=OFFICIAL)
def sos_without_location(db: Session = Depends(get_db)):
    """SOS with no known location (usually an SMS from a feature phone): the control room calls them back."""
    em = _need_emergency(db)
    people, assess = engine.assessments_now(db, em)
    no_loc = {int(p.id) for p in people if p.sos and p.last_location is None}
    rows = db.scalars(select(m.Citizen).where(m.Citizen.id.in_(no_loc))).all() if no_loc else []
    now = clock.now()
    # A call-back marked handled stays hidden until that person sends a newer HELP.
    rows = [c for c in rows if not (c.sos_handled_at and c.sos_at <= c.sos_handled_at <= now)]
    return [{"id": c.id, "name": c.name, "phone": c.phone, "pincode": c.home_pincode, "note": c.sos_note,
             "sos_at": c.sos_at} for c in sorted(rows, key=lambda c: c.sos_at)]


@router.post("/ops/sos-callbacks/{cid}/handled", dependencies=OFFICIAL)
def callback_handled(cid: int, db: Session = Depends(get_db)):
    """The control room called this person back. They still count as SOS for rescue scoring."""
    c = db.get(m.Citizen, cid)
    if not c:
        raise HTTPException(404)
    c.sos_handled_at = clock.now()
    db.commit()
    live.publish("callback", {"citizen_id": cid})
    return {"ok": True}


# ---------- citizen reports (Wire v1 REPORT flag: "I see a flooded road ...") ----------

REPORT_CAUSE = {"flooded_road": "flooding", "landslide": "landslide", "tree_obstacle": "tree_fall",
                "building_collapse": "debris", "fire": "other", "live_wire": "other", "people_trapped": "other",
                "other": "other"}


def _report_dict(x: m.CitizenReport, c: Optional[m.Citizen]) -> dict:
    lat, lon = to_latlon(x.location)
    return {"id": x.id, "at": x.at, "kind": x.kind, "people": x.people, "note": x.note, "lat": lat, "lon": lon,
            "source": x.source, "status": x.status, "road_block_id": x.road_block_id, "citizen_id": x.citizen_id,
            "name": c.name if c else None, "phone": c.phone if c else None}


@router.get("/ops/reports", dependencies=OFFICIAL)
def list_reports(include_closed: bool = False, limit: int = Query(200, le=1000), db: Session = Depends(get_db)):
    q = select(m.CitizenReport).where(m.CitizenReport.at <= clock.now())
    if not include_closed:
        q = q.where(m.CitizenReport.status.in_(("new", "verified")))
    rows = db.scalars(q.order_by(m.CitizenReport.at.desc()).limit(limit)).all()
    people = {c.id: c for c in db.scalars(select(m.Citizen).where(m.Citizen.id.in_({r.citizen_id for r in rows}))).all()}
    return [_report_dict(r, people.get(r.citizen_id)) for r in rows]


def _report_or_404(db: Session, rid: int) -> m.CitizenReport:
    x = db.get(m.CitizenReport, rid)
    if x is None:
        raise HTTPException(404, "unknown report")
    return x


@router.post("/ops/reports/{rid}/verify", dependencies=OFFICIAL)
def verify_report(rid: int, db: Session = Depends(get_db)):
    """Confirmed by an official: shown to citizens on their map."""
    x = _report_or_404(db, rid)
    x.status, x.handled_at = "verified", clock.now()
    db.commit()
    live.publish("report", {"id": x.id, "status": x.status})
    return {"ok": True}


@router.post("/ops/reports/{rid}/dismiss", dependencies=OFFICIAL)
def dismiss_report(rid: int, db: Session = Depends(get_db)):
    x = _report_or_404(db, rid)
    x.status, x.handled_at = "dismissed", clock.now()
    db.commit()
    live.publish("report", {"id": x.id, "status": x.status})
    return {"ok": True}


class ReportBlockIn(BaseModel):
    radius_m: float = Field(default=60, ge=15, le=500)
    status: str = Field(default="flooded", pattern="^(blocked|flooded|risky)$")


@router.post("/ops/reports/{rid}/block", dependencies=OFFICIAL)
def report_to_block(rid: int, bg: BackgroundTasks, body: Optional[ReportBlockIn] = None, db: Session = Depends(get_db)):
    """"Make road block": a circle around the reported spot becomes a road block (source "report");
    routing avoids it and households whose route crossed it are rerouted with the reason."""
    body = body or ReportBlockIn()
    x = _report_or_404(db, rid)
    if x.road_block_id:
        return {"id": x.road_block_id, "already": True}
    lat, lon = to_latlon(x.location)
    status = "risky" if body.status == "risky" else ("flooded" if x.kind == "flooded_road" else "blocked")
    note = f"Citizen report: {x.kind.replace('_', ' ')}" + (f" ({x.note})" if x.note else "")
    r = m.RoadBlock(area=circle_wkt(lat, lon, body.radius_m), status=status, source="report",
                    cause=REPORT_CAUSE.get(x.kind, "other"), note=note[:200], ref=f"report:{x.id}",
                    created_at=clock.now(), updated_at=clock.now())
    db.add(r)
    db.flush()
    x.status, x.road_block_id, x.handled_at = "blocked", r.id, clock.now()
    db.commit()
    live.publish("road", {"id": r.id, "status": r.status, "source": "report"})
    if r.status in ("blocked", "flooded"):
        bg.add_task(rebalance_in_background, f"citizen report: {x.kind}")
    return {"id": r.id, "already": False}


@router.get("/ops/feed", dependencies=OFFICIAL)
def live_feed(limit: int = Query(40, ge=1, le=200), db: Session = Depends(get_db)):
    """Latest incoming SMS (feature phones, no-data pings) and field-sensor readings, newest first."""
    now = clock.now()
    items = []
    for x in db.scalars(select(m.SmsLog).where(m.SmsLog.at <= now)
                        .order_by(m.SmsLog.at.desc(), m.SmsLog.id.desc()).limit(limit)).all():
        items.append({"type": "sms", "id": f"sms{x.id}", "at": x.at, "phone": x.phone, "body": x.body,
                      "kind": x.kind, "reply": x.reply, "citizen_id": x.citizen_id,
                      "means": explain(x.body), "reply_means": explain_reply(x.reply)})
    nodes = {n.id: n for n in db.scalars(select(m.SensorNode)).all()}
    for x in db.scalars(select(m.SensorReading).where(m.SensorReading.at <= now)
                        .order_by(m.SensorReading.at.desc(), m.SensorReading.id.desc()).limit(limit)).all():
        n = nodes.get(x.node_id)
        items.append({"type": "sensor", "id": f"sen{x.id}", "at": x.at, "node_id": x.node_id,
                      "name": n.name if n else "", "water_cm": x.water_cm, "battery_v": x.battery_v, "rssi": x.rssi,
                      "threshold_cm": n.flood_threshold_cm if n else None,
                      "over": bool(n and x.water_cm >= n.flood_threshold_cm)})
    for x in db.scalars(select(m.CitizenReport).where(m.CitizenReport.at <= now)
                        .order_by(m.CitizenReport.at.desc()).limit(limit)).all():
        lat, lon = to_latlon(x.location)
        items.append({"type": "report", "id": f"rep{x.id}", "report_id": x.id, "at": x.at, "kind": x.kind,
                      "people": x.people, "note": x.note, "lat": lat, "lon": lon, "status": x.status,
                      "source": x.source, "citizen_id": x.citizen_id})
    items.sort(key=lambda i: i["at"], reverse=True)
    return items[:limit]


def _unit_people(db: Session) -> dict[str, list[m.Citizen]]:
    out: dict[str, list[m.Citizen]] = {}
    for c in db.scalars(select(m.Citizen)).all():
        out.setdefault(engine.unit_key(c), []).append(c)
    return out


@router.get("/ops/route-network")
def route_network(db: Session = Depends(get_db)):
    """Every road segment people are told to walk on, with how many people use it (map line width)."""
    em = _need_emergency(db)
    # Polled every 5 s by every dashboard; it only changes when allocation / reroute publishes.
    return memo.cached(f"routenet:{em.id}", 30, lambda: _route_network(db, em))


def _route_network(db: Session, em: m.Emergency) -> dict:
    people = {k: len(v) for k, v in _unit_people(db).items()}
    edges: dict[int, dict] = {}
    for a in db.scalars(select(m.Assignment).where(m.Assignment.emergency_id == em.id, m.Assignment.route.is_not(None))).all():
        pts = [(round(x, 5), round(y, 5)) for x, y in to_shape(a.route).coords]   # 1 m: halves the payload
        n = people.get(a.unit_key, 1)
        for eid, i0, i1 in a.route_edges or []:
            e = edges.get(eid)
            if e is None:
                edges[eid] = {"coords": pts[i0:i1 + 1], "people": n, "units": 1}
            else:
                e["people"] += n
                e["units"] += 1
    feats = [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": e["coords"]},
              "properties": {"edge_id": eid, "people": e["people"], "units": e["units"]}}
             for eid, e in edges.items() if len(e["coords"]) >= 2]
    return {"type": "FeatureCollection", "features": feats,
            "max_people": max((f["properties"]["people"] for f in feats), default=0)}


@router.get("/ops/route-changes", dependencies=OFFICIAL)
def route_changes(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db)):
    """Households rerouted or moved to another shelter, newest first, with the reason and message."""
    em = _need_emergency(db)
    units = _unit_people(db)
    names = dict(db.execute(select(m.Shelter.id, m.Shelter.name)).all())
    codes = dict(db.execute(select(m.Group.id, m.Group.code)).all())
    rows = db.scalars(select(m.RouteChange).where(m.RouteChange.emergency_id == em.id, m.RouteChange.at <= clock.now())
                      .order_by(m.RouteChange.at.desc(), m.RouteChange.id.desc()).limit(limit)).all()
    keys = {c.unit_key for c in rows}
    routes = {a.unit_key: a for a in db.scalars(select(m.Assignment).where(          # one query, not one per row
        m.Assignment.emergency_id == em.id, m.Assignment.unit_key.in_(keys or {""}))).all()}
    out = []
    for c in rows:
        members = units.get(c.unit_key, [])
        a = routes.get(c.unit_key)
        gid = members[0].group_id if members else None
        out.append({"id": c.id, "at": c.at, "kind": c.kind, "reason": c.reason, "message": c.message, "people": c.people,
                    "unit_key": c.unit_key, "names": [x.name for x in members][:6],
                    "phones": [x.phone for x in members if not x.smartphone],
                    "all_phones": [x.phone for x in members][:6], "family_code": codes.get(gid) if gid else None,
                    "road_block_id": c.road_block_id, "old_shelter": names.get(c.old_shelter_id),
                    "new_shelter": names.get(c.new_shelter_id), "old_m": c.old_m, "new_m": c.new_m,
                    "route": {"type": "LineString", "coordinates": [list(p) for p in to_shape(a.route).coords]}
                    if a is not None and a.route is not None else None})
    return out


@router.get("/ops/reconciliation")
def reconciliation(db: Session = Depends(get_db)):
    r = engine.reconciliation(db, _need_emergency(db))
    return {"total": r.total, "households": r.households, "counts": r.counts, "split_groups": r.split_groups,
            "outside_area": getattr(r, "outside_area", 0),
            "by_area": [a.__dict__ for a in r.by_area]}


@router.get("/ops/settings")
def detector_settings():
    """Detector thresholds, shown on the dashboard so judges can see exactly how scoring works."""
    return {k: getattr(st, k) for k in (
        "EXPECTED_PING_S", "SILENT_AFTER_INTERVALS", "DWELL_THRESHOLD_S", "LOW_BATTERY_PCT",
        "OUTAGE_CELL_M", "OUTAGE_RATIO", "CLUSTER_RADIUS_M", "RESCUE_THRESHOLD", "WATCH_THRESHOLD")}


# ---------- replay clock ----------

class ClockIn(BaseModel):
    at: datetime
    speed: float = Field(default=1.0, gt=0, le=3600)


@router.get("/ops/perf", dependencies=OFFICIAL)
def perf(reset: bool = False, db: Session = Depends(get_db)):
    """Server-side latency per route since the start (or the last reset), all worker processes:
    p50 / p95 / p99 ms. The other processes' numbers are up to 5 s old."""
    from ..http_cache import perf_all, perf_reset, perf_summary
    out = perf_summary(perf_all(db))
    if reset:
        perf_reset(db)
    return out


@router.get("/ops/clock")
async def get_clock():                 # no DB: answered on the event loop, never queued behind the thread pool
    return clock.status()


def _clock_changed(db: Session, bg: BackgroundTasks) -> dict:
    """Save the clock (so an API restart mid-demo keeps the replay) and re-score everyone at the new time."""
    engine.save_clock(db)
    live.publish("clock", clock.status())
    bg.add_task(detect_in_background)
    return clock.status()


@router.post("/ops/clock", dependencies=OFFICIAL)
def set_clock(body: ClockIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    clock.set_simulated(body.at, body.speed)
    return _clock_changed(db, bg)


@router.delete("/ops/clock", dependencies=OFFICIAL)
def reset_clock(bg: BackgroundTasks, db: Session = Depends(get_db)):
    clock.reset()
    return _clock_changed(db, bg)


# ---------- privacy: what location data is stored, and when it is deleted (services/privacy.py) ----------

@router.get("/ops/privacy", dependencies=OFFICIAL)
def privacy_overview(db: Session = Depends(get_db)):
    return privacy.overview(db)


@router.post("/ops/privacy/{eid}/purge", dependencies=OFFICIAL)
def privacy_purge_now(eid: int, db: Session = Depends(get_db)):
    em = db.get(m.Emergency, eid)
    if em is None:
        raise HTTPException(404)
    if em.active:
        raise HTTPException(409, "end the emergency first: rescue teams still need the locations")
    if not privacy.is_real(em):
        raise HTTPException(409, "an archive replay holds simulated people only; it is kept for the demo")
    if em.purged_at:
        raise HTTPException(409, "already deleted")
    return privacy.purge(db, em, reason="deleted by an official")


# ---------- situation report (services/sitrep.py) ----------

@router.get("/ops/sitrep", dependencies=OFFICIAL)
def sitrep(db: Session = Depends(get_db)):
    from ..services import sitrep as sr
    return sr.build(db, _need_emergency(db))


@router.get("/ops/sitrep.csv", dependencies=OFFICIAL)
def sitrep_csv(section: str = "areas", db: Session = Depends(get_db)):
    from fastapi.responses import Response
    from ..services import sitrep as sr
    try:
        body = sr.csv_table(sr.build(db, _need_emergency(db)), section)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return Response(body, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="sitrep-{section}.csv"'})
