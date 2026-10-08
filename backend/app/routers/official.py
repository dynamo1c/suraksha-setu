"""Official / rescue-team dashboard API: emergencies, hazards, shelters, roads, operations."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import stranded as st
from ..db import get_db
from ..services import clock, engine, live, routing
from ..services.geom import circle_wkt, point_wkt, polygon_wkt, to_geojson_polygon, to_latlon
from .common import detect_in_background, rebalance_in_background

router = APIRouter(prefix="/api", tags=["officials"])

LatLonList = list[tuple[float, float]]   # [(lat, lon), ...]


# ---------- emergencies & hazards ----------

class EmergencyIn(BaseModel):
    name: str
    kind: str = "cyclone"
    zone: LatLonList = Field(min_length=3)


class HazardIn(BaseModel):
    name: str = Field(default="", max_length=80)
    kind: str = "flood"
    severity: float = Field(ge=0, le=1)
    area: LatLonList = Field(min_length=3)
    source: str = "official"


@router.post("/emergencies")
def declare(body: EmergencyIn, db: Session = Depends(get_db)):
    for old in db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True))).all():
        old.active, old.ended_at = False, clock.now()
    em = m.Emergency(name=body.name, kind=body.kind, zone=polygon_wkt(body.zone), declared_at=clock.now())
    db.add(em)
    db.commit()
    live.publish("emergency_declared", {"id": em.id, "name": em.name, "kind": em.kind})
    return {"id": em.id}


@router.post("/emergencies/{eid}/end")
def end_emergency(eid: int, db: Session = Depends(get_db)):
    em = db.get(m.Emergency, eid)
    if not em:
        raise HTTPException(404)
    em.active, em.ended_at = False, clock.now()
    db.commit()
    live.publish("emergency_ended", {"id": eid})
    return {"ok": True}


@router.get("/emergencies/active")
def get_active(db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    if not em:
        return None
    return {"id": em.id, "name": em.name, "kind": em.kind, "declared_at": em.declared_at,
            "zone": to_geojson_polygon(em.zone)}


@router.post("/hazards")
def add_hazard(body: HazardIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    if not em:
        raise HTTPException(409, "declare an emergency first")
    z = m.HazardZone(emergency_id=em.id, name=body.name, kind=body.kind, severity=body.severity,
                     area=polygon_wkt(body.area), source=body.source, updated_at=clock.now())
    db.add(z)
    db.commit()
    live.publish("hazard", {"id": z.id})
    bg.add_task(rebalance_in_background, "hazard zone added")
    return {"id": z.id}


@router.get("/hazards")
def list_hazards(db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    if not em:
        return []
    return [{"id": z.id, "name": z.name, "kind": z.kind, "severity": z.severity, "source": z.source,
             "area": to_geojson_polygon(z.area)}
            for z in db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id)).all()]


@router.delete("/hazards/{hid}")
def delete_hazard(hid: int, db: Session = Depends(get_db)):
    z = db.get(m.HazardZone, hid)
    if z:
        db.delete(z)
        db.commit()
    return {"ok": True}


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


class ShelterPatch(BaseModel):
    status: Optional[str] = Field(default=None, pattern="^(open|closed)$")
    capacity: Optional[int] = Field(default=None, gt=0)
    supplies: Optional[dict] = None


@router.get("/shelters")
def list_shelters(db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    inside: dict[int, int] = {}
    assigned: dict[int, int] = {}
    if em:
        for sid in engine.checked_in(db, em).values():
            inside[sid] = inside.get(sid, 0) + 1
        sizes = dict(db.execute(select(m.Citizen.group_id, func.count()).group_by(m.Citizen.group_id)).all())
        for a in db.scalars(select(m.Assignment).where(m.Assignment.emergency_id == em.id,
                                                       m.Assignment.shelter_id.is_not(None))).all():
            kind, _, ident = a.unit_key.partition(":")
            n = sizes.get(int(ident), 1) if kind == "g" else 1
            assigned[a.shelter_id] = assigned.get(a.shelter_id, 0) + n
    out = []
    for s in db.scalars(select(m.Shelter).order_by(m.Shelter.id)).all():
        lat, lon = to_latlon(s.location)
        out.append({"id": s.id, "name": s.name, "address": s.address, "pincode": s.pincode, "lat": lat, "lon": lon,
                    "capacity": s.capacity, "status": s.status, "contact_phone": s.contact_phone,
                    "supplies": s.supplies, "checked_in": inside.get(s.id, 0), "assigned": assigned.get(s.id, 0)})
    return out


@router.post("/shelters")
def create_shelter(body: ShelterIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    s = m.Shelter(name=body.name, location=point_wkt(body.lat, body.lon), capacity=body.capacity,
                  address=body.address, pincode=body.pincode, contact_phone=body.contact_phone,
                  supplies=body.supplies)
    db.add(s)
    db.commit()
    live.publish("shelter", {"id": s.id})
    bg.add_task(rebalance_in_background, f"shelter {s.name} added")
    return {"id": s.id}


@router.patch("/shelters/{sid}")
def update_shelter(sid: int, body: ShelterPatch, bg: BackgroundTasks, db: Session = Depends(get_db)):
    s = db.get(m.Shelter, sid)
    if not s:
        raise HTTPException(404)
    for f, v in body.model_dump(exclude_none=True).items():
        setattr(s, f, v)
    db.commit()
    live.publish("shelter", {"id": s.id, "status": s.status})
    bg.add_task(rebalance_in_background, f"shelter {s.name} updated")
    return {"ok": True}


# ---------- roads ----------

class RoadBlockIn(BaseModel):
    area: Optional[LatLonList] = None              # drawn polygon, or ...
    lat: Optional[float] = None                    # ... a point plus radius
    lon: Optional[float] = None
    radius_m: float = 50
    status: str = Field(default="blocked", pattern="^(blocked|flooded|risky)$")
    source: str = Field(default="official", pattern="^(official|sensor|ai|report)$")
    note: str = ""


@router.get("/roads")
def list_roads(include_cleared: bool = False, db: Session = Depends(get_db)):
    q = select(m.RoadBlock)
    if not include_cleared:
        q = q.where(m.RoadBlock.status != "cleared")
    return [{"id": r.id, "status": r.status, "source": r.source, "note": r.note, "updated_at": r.updated_at,
             "area": to_geojson_polygon(r.area)} for r in db.scalars(q).all()]


@router.post("/roads")
def block_road(body: RoadBlockIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    if body.area and len(body.area) >= 3:
        geom = polygon_wkt(body.area)
    elif body.lat is not None and body.lon is not None:
        geom = circle_wkt(body.lat, body.lon, body.radius_m)
    else:
        raise HTTPException(422, "give an area polygon or lat/lon")
    r = m.RoadBlock(area=geom, status=body.status, source=body.source, note=body.note,
                    created_at=clock.now(), updated_at=clock.now())
    db.add(r)
    db.commit()
    live.publish("road", {"id": r.id, "status": r.status, "source": r.source})
    if r.status in ("blocked", "flooded"):
        bg.add_task(rebalance_in_background, "road blocked")
    return {"id": r.id}


@router.get("/route")
def safe_route(from_lat: float, from_lon: float, to_lat: float, to_lon: float,
               profile: str = Query("car", pattern="^(car|foot)$"), db: Session = Depends(get_db)):
    """Safe route avoiding every blocked/flooded road, e.g. a rescue team to a task."""
    r = routing.route((from_lat, from_lon), (to_lat, to_lon), engine.blocked_areas(db), profile)
    if r is None:
        raise HTTPException(409, "no safe route: every way in is blocked")
    return r


@router.patch("/roads/{rid}")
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
    status: Optional[str] = Field(default=None, pattern="^(open|assigned|en_route|done|false_alarm)$")
    team: Optional[str] = None
    notes: Optional[str] = None


def _need_emergency(db: Session) -> m.Emergency:
    em = engine.active_emergency(db)
    if not em:
        raise HTTPException(409, "no active emergency")
    return em


@router.post("/ops/allocate")
def allocate_now(db: Session = Depends(get_db)):
    summary = engine.run_allocation(db, _need_emergency(db))
    live.publish("allocation", summary)
    return summary


@router.post("/ops/detect")
def detect_now(db: Session = Depends(get_db)):
    summary = engine.run_detector(db, _need_emergency(db))
    live.publish("rescue", summary)
    return summary


@router.get("/ops/rescue-tasks")
def rescue_tasks(include_done: bool = False, db: Session = Depends(get_db)):
    em = _need_emergency(db)
    q = select(m.RescueTask).where(m.RescueTask.emergency_id == em.id)
    if not include_done:
        q = q.where(m.RescueTask.status.not_in(("done", "false_alarm")))
    names = dict(db.execute(select(m.Citizen.id, m.Citizen.name)).all())
    phones = dict(db.execute(select(m.Citizen.id, m.Citizen.phone)).all())
    out = []
    for t in db.scalars(q.order_by(m.RescueTask.priority.desc())).all():
        lat, lon = to_latlon(t.location)
        out.append({"id": t.id, "lat": lat, "lon": lon, "priority": t.priority, "max_score": t.max_score,
                    "people": [{"id": c, "name": names.get(c), "phone": phones.get(c)} for c in t.citizen_ids],
                    "outage_area": t.outage_area, "reasons": t.reasons, "status": t.status, "team": t.team,
                    "notes": t.notes, "updated_at": t.updated_at})
    return out


@router.patch("/ops/rescue-tasks/{tid}")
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


@router.get("/ops/people")
def people_map(db: Session = Depends(get_db)):
    """Every tracked person's last position and status, for the live map."""
    em = _need_emergency(db)
    people, assess = engine.assessments_now(db, em)
    return [{"id": int(p.id), "lat": p.last_location[0], "lon": p.last_location[1],
             "status": assess[p.id].status, "score": assess[p.id].score, "reasons": assess[p.id].reasons,
             "last_ping_at": p.last_ping_at, "battery": p.battery_pct}
            for p in people if p.last_location is not None]


@router.get("/ops/sos-callbacks")
def sos_without_location(db: Session = Depends(get_db)):
    """SOS with no known location (usually an SMS from a feature phone): the control room calls them back."""
    em = _need_emergency(db)
    people, assess = engine.assessments_now(db, em)
    no_loc = {int(p.id) for p in people if p.sos and p.last_location is None}
    rows = db.scalars(select(m.Citizen).where(m.Citizen.id.in_(no_loc))).all() if no_loc else []
    return [{"id": c.id, "name": c.name, "phone": c.phone, "pincode": c.home_pincode, "note": c.sos_note,
             "sos_at": c.sos_at} for c in sorted(rows, key=lambda c: c.sos_at)]


@router.get("/ops/reconciliation")
def reconciliation(db: Session = Depends(get_db)):
    r = engine.reconciliation(db, _need_emergency(db))
    return {"total": r.total, "counts": r.counts, "split_groups": r.split_groups,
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


@router.get("/ops/clock")
def get_clock():
    return clock.status()


def _clock_changed(db: Session, bg: BackgroundTasks) -> dict:
    """Save the clock (so an API restart mid-demo keeps the replay) and re-score everyone at the new time."""
    engine.save_clock(db)
    live.publish("clock", clock.status())
    bg.add_task(detect_in_background)
    return clock.status()


@router.post("/ops/clock")
def set_clock(body: ClockIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    clock.set_simulated(body.at, body.speed)
    return _clock_changed(db, bg)


@router.delete("/ops/clock")
def reset_clock(bg: BackgroundTasks, db: Session = Depends(get_db)):
    clock.reset()
    return _clock_changed(db, bg)
