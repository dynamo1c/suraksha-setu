"""Official / rescue-team dashboard API: emergencies, hazards, shelters, roads, operations."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from geoalchemy2.shape import to_shape
from shapely.geometry import Polygon as ShapelyPolygon
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import road_risk as rr
from ..core import roadblock as rb
from ..core import stranded as st
from ..config import settings
from ..db import get_db
from ..services import clock, engine, live, memo, routing, scenario
from ..services.geom import circle_wkt, point_wkt, polygon_wkt, to_geojson_line, to_geojson_polygon, to_latlon
from ..services.reroute import linestring_wkt
from .common import OFFICIAL, detect_in_background, rebalance_in_background
from .data import road_risks, zone_severities

router = APIRouter(prefix="/api", tags=["officials"])

LatLonList = list[tuple[float, float]]   # [(lat, lon), ...]


# ---------- emergencies & hazards ----------

class EmergencyIn(BaseModel):
    name: str
    kind: str = "cyclone"
    zone: LatLonList = Field(min_length=3)
    scenario: Optional[str] = None          # core/scenarios.py id; default = the current mode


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
    em = m.Emergency(name=body.name, kind=body.kind, zone=polygon_wkt(body.zone), declared_at=clock.now(),
                     scenario=scenario.current())
    db.add(em)
    db.commit()
    live.publish("emergency_declared", {"id": em.id, "name": em.name, "kind": em.kind})
    return {"id": em.id}


@router.post("/emergencies/{eid}/end", dependencies=OFFICIAL)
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
    return {"id": z.id}


@router.get("/hazards")
def list_hazards(db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    if not em:
        return []
    return [{"id": z.id, "name": z.name, "kind": z.kind, "severity": z.severity, "source": z.source,
             "blocks_routes": z.blocks_routes, "area": to_geojson_polygon(z.area)}
            for z in db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id)).all()]


@router.delete("/hazards/{hid}", dependencies=OFFICIAL)
def delete_hazard(hid: int, bg: BackgroundTasks, db: Session = Depends(get_db)):
    z = db.get(m.HazardZone, hid)
    if z:
        db.delete(z)
        db.commit()
        live.publish("hazard", {"id": hid, "deleted": True})
        bg.add_task(rebalance_in_background, "hazard zone removed")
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


SUPPLY_LEVEL = "^(ok|low|out|unknown)$"


class Supplies(BaseModel):
    """Supply status an official keeps up to date (e.g. from the shelter in-charge's phone calls)."""
    food: str = Field(default="unknown", pattern=SUPPLY_LEVEL)
    water: str = Field(default="unknown", pattern=SUPPLY_LEVEL)
    medical: str = Field(default="unknown", pattern=SUPPLY_LEVEL)
    power: str = Field(default="unknown", pattern=SUPPLY_LEVEL)
    notes: str = Field(default="", max_length=300)


class ShelterPatch(BaseModel):
    status: Optional[str] = Field(default=None, pattern="^(open|closed)$")
    capacity: Optional[int] = Field(default=None, gt=0)
    supplies: Optional[Supplies] = None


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
    for s in db.scalars(select(m.Shelter).order_by(m.Shelter.id)).all():
        lat, lon = to_latlon(s.location)
        z = st.hazard_at((lat, lon), zones)
        empty = dict.fromkeys(NEEDS, 0)
        out.append({"id": s.id, "name": s.name, "address": s.address, "pincode": s.pincode, "lat": lat, "lon": lon,
                    "capacity": s.capacity, "status": s.status, "contact_phone": s.contact_phone,
                    "supplies": s.supplies or {}, "checked_in": inside.get(s.id, 0), "assigned": assigned.get(s.id, 0),
                    "hazard": round(z.severity, 2) if z else 0.0,
                    "needs": {"assigned": {**empty, **needs_assigned.get(s.id, {})},
                              "checked_in": {**empty, **needs_in.get(s.id, {})}}})
    return out


@router.post("/shelters", dependencies=OFFICIAL)
def create_shelter(body: ShelterIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    s = m.Shelter(name=body.name, location=point_wkt(body.lat, body.lon), capacity=body.capacity,
                  address=body.address, pincode=body.pincode, contact_phone=body.contact_phone,
                  supplies=body.supplies)
    db.add(s)
    db.commit()
    live.publish("shelter", {"id": s.id})
    bg.add_task(rebalance_in_background, f"shelter {s.name} added")
    return {"id": s.id}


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
    q = select(m.RoadBlock)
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
    status: Optional[str] = Field(default=None, pattern="^(open|assigned|en_route|done|false_alarm)$")
    team: Optional[str] = None
    notes: Optional[str] = None


def _need_emergency(db: Session) -> m.Emergency:
    em = engine.active_emergency(db)
    if not em:
        raise HTTPException(409, "no active emergency")
    return em


@router.post("/ops/allocate", dependencies=OFFICIAL)
def allocate_now(db: Session = Depends(get_db)):
    summary = engine.run_allocation(db, _need_emergency(db))
    live.publish("allocation", summary)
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
        q = q.where(m.RescueTask.status.not_in(("done", "false_alarm")))
    info = {cid: (name, phone, gid) for cid, name, phone, gid in db.execute(
        select(m.Citizen.id, m.Citizen.name, m.Citizen.phone, m.Citizen.group_id)).all()}
    out = []
    for t in db.scalars(q.order_by(m.RescueTask.priority.desc())).all():
        lat, lon = to_latlon(t.location)
        units = {f"g:{info[c][2]}" if c in info and info[c][2] else f"c:{c}" for c in t.citizen_ids}
        out.append({"id": t.id, "lat": lat, "lon": lon, "priority": t.priority, "max_score": t.max_score,
                    "households": len(units),
                    "people": [{"id": c, "name": info.get(c, (None,))[0], "phone": info.get(c, (None, None))[1]}
                               for c in t.citizen_ids],
                    "outage_area": t.outage_area, "reasons": t.reasons, "status": t.status, "team": t.team,
                    "notes": t.notes, "updated_at": t.updated_at})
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


@router.get("/ops/feed", dependencies=OFFICIAL)
def live_feed(limit: int = Query(40, ge=1, le=200), db: Session = Depends(get_db)):
    """Latest incoming SMS (feature phones, no-data pings) and field-sensor readings, newest first."""
    now = clock.now()
    items = []
    for x in db.scalars(select(m.SmsLog).where(m.SmsLog.at <= now)
                        .order_by(m.SmsLog.at.desc(), m.SmsLog.id.desc()).limit(limit)).all():
        items.append({"type": "sms", "id": f"sms{x.id}", "at": x.at, "phone": x.phone, "body": x.body,
                      "kind": x.kind, "reply": x.reply, "citizen_id": x.citizen_id})
    nodes = {n.id: n for n in db.scalars(select(m.SensorNode)).all()}
    for x in db.scalars(select(m.SensorReading).where(m.SensorReading.at <= now)
                        .order_by(m.SensorReading.at.desc(), m.SensorReading.id.desc()).limit(limit)).all():
        n = nodes.get(x.node_id)
        items.append({"type": "sensor", "id": f"sen{x.id}", "at": x.at, "node_id": x.node_id,
                      "name": n.name if n else "", "water_cm": x.water_cm, "battery_v": x.battery_v, "rssi": x.rssi,
                      "threshold_cm": n.flood_threshold_cm if n else None,
                      "over": bool(n and x.water_cm >= n.flood_threshold_cm)})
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
    out = []
    for c in db.scalars(select(m.RouteChange).where(m.RouteChange.emergency_id == em.id, m.RouteChange.at <= clock.now())
                        .order_by(m.RouteChange.at.desc(), m.RouteChange.id.desc()).limit(limit)).all():
        members = units.get(c.unit_key, [])
        a = db.scalars(select(m.Assignment).where(m.Assignment.emergency_id == em.id, m.Assignment.unit_key == c.unit_key)).first()
        out.append({"id": c.id, "at": c.at, "kind": c.kind, "reason": c.reason, "message": c.message, "people": c.people,
                    "unit_key": c.unit_key, "names": [x.name for x in members][:6],
                    "phones": [x.phone for x in members if not x.smartphone],
                    "road_block_id": c.road_block_id, "old_shelter": names.get(c.old_shelter_id),
                    "new_shelter": names.get(c.new_shelter_id), "old_m": c.old_m, "new_m": c.new_m,
                    "route": {"type": "LineString", "coordinates": [list(p) for p in to_shape(a.route).coords]}
                    if a is not None and a.route is not None else None})
    return out


@router.get("/ops/reconciliation")
def reconciliation(db: Session = Depends(get_db)):
    r = engine.reconciliation(db, _need_emergency(db))
    return {"total": r.total, "households": r.households, "counts": r.counts, "split_groups": r.split_groups,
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


@router.post("/ops/clock", dependencies=OFFICIAL)
def set_clock(body: ClockIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    clock.set_simulated(body.at, body.speed)
    return _clock_changed(db, bg)


@router.delete("/ops/clock", dependencies=OFFICIAL)
def reset_clock(bg: BackgroundTasks, db: Session = Depends(get_db)):
    clock.reset()
    return _clock_changed(db, bg)
