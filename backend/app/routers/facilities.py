"""Shelter and hospital directory for the covered regions, and the boundary-first shelter flow.

1. officials draw the emergency boundary;
2. GET /api/facilities/in-zone lists what is inside: designated (official-list) shelters,
   candidate buildings (schools, colleges, halls, cyclone shelters ...) and hospitals;
3. POST /api/facilities/activate turns the chosen ones into open shelters and re-allocates.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from .. import models as m
from ..core import stranded as st
from ..db import get_db
from ..services import engine, live
from ..services.geom import point_wkt, to_latlon
from .common import OFFICIAL, rebalance_in_background

router = APIRouter(prefix="/api/facilities", tags=["facilities"])

SHELTER_KINDS = ("cyclone_shelter", "relief_centre", "school", "college", "community_hall", "marriage_hall", "worship", "other")
HOSPITAL_KINDS = ("hospital", "clinic")
UNSAFE = 0.4


class FacilityIn(BaseModel):
    source: str = Field(pattern="^(osm|official|manual)$")
    source_ref: Optional[str] = Field(default=None, max_length=60)
    list_name: Optional[str] = Field(default=None, max_length=80)
    name: str = Field(default="", max_length=160)
    kind: str = Field(pattern="^(hospital|clinic|school|college|community_hall|marriage_hall|worship|cyclone_shelter|relief_centre|other)$")
    lat: float
    lon: float
    area_m2: Optional[float] = None
    levels: Optional[int] = None
    capacity: Optional[int] = None
    capacity_basis: str = Field(default="", max_length=80)
    designated: bool = False
    address: str = Field(default="", max_length=200)
    district: Optional[str] = Field(default=None, max_length=60)
    state: Optional[str] = Field(default=None, max_length=40)
    pincode: Optional[str] = Field(default=None, max_length=6)
    phone: Optional[str] = Field(default=None, max_length=30)
    emergency: Optional[bool] = None


class ImportIn(BaseModel):
    facilities: list[FacilityIn]


def _row(f: FacilityIn) -> dict:
    d = f.model_dump(exclude={"lat", "lon"})
    d["location"] = point_wkt(f.lat, f.lon)
    return d


@router.post("/import", dependencies=OFFICIAL)
def import_facilities(body: ImportIn, db: Session = Depends(get_db)):
    """Upsert by source_ref (re-running an import never duplicates)."""
    rows = [_row(f) for f in body.facilities if f.source_ref]
    if rows:
        stmt = pg_insert(m.Facility).values(rows)
        cols = {c: stmt.excluded[c] for c in rows[0] if c != "source_ref"}
        db.execute(stmt.on_conflict_do_update(index_elements=["source_ref"], set_=cols))
    for f in body.facilities:
        if not f.source_ref:
            db.add(m.Facility(**_row(f)))
    db.commit()
    return {"imported": len(body.facilities)}


def _dict(f: m.Facility, shelter_of: dict[int, m.Shelter], zones=None) -> dict:
    lat, lon = to_latlon(f.location)
    s = shelter_of.get(f.id)
    z = st.hazard_at((lat, lon), zones) if zones else None
    return {"id": f.id, "name": f.name or f.kind.replace("_", " ").title(), "kind": f.kind, "lat": lat, "lon": lon,
            "capacity": f.capacity, "capacity_basis": f.capacity_basis, "designated": f.designated, "source": f.source,
            "list_name": f.list_name, "address": f.address, "district": f.district, "state": f.state, "pincode": f.pincode,
            "phone": f.phone, "emergency": f.emergency, "area_m2": f.area_m2,
            "shelter_id": s.id if s else None, "shelter_status": s.status if s else None,
            "hazard": round(z.severity, 2) if z else 0.0}


def _shelters_by_facility(db: Session) -> dict[int, m.Shelter]:
    return {s.facility_id: s for s in db.scalars(select(m.Shelter).where(m.Shelter.facility_id.is_not(None))).all()}


@router.get("")
def facilities_in_view(bbox: str = Query(..., description="west,south,east,north"), kinds: Optional[str] = None,
                       limit: int = Query(3000, le=10000), db: Session = Depends(get_db)):
    """Facilities inside the map view (for the map layer)."""
    w, s, e, n = (float(x) for x in bbox.split(","))
    q = select(m.Facility).where(func.ST_Intersects(m.Facility.location, func.ST_MakeEnvelope(w, s, e, n, 4326)))
    if kinds:
        q = q.where(m.Facility.kind.in_(kinds.split(",")))
    q = q.order_by(m.Facility.designated.desc(), m.Facility.capacity.desc().nulls_last()).limit(limit)
    shelters = _shelters_by_facility(db)
    rows = db.scalars(q).all()
    # The map asks for up to 4,000 at a time: empty fields are left out (about 40 % smaller).
    compact = [{k: v for k, v in _dict(f, shelters).items() if v not in (None, False, 0.0, "")} for f in rows]
    return {"count": len(rows), "truncated": len(rows) == limit, "facilities": compact}


@router.get("/search")
def search(q: str = "", kind: Optional[str] = None, state: Optional[str] = None, designated: Optional[bool] = None,
           limit: int = Query(50, le=500), db: Session = Depends(get_db)):
    """The directory: search by name, address, district or pincode."""
    stmt = select(m.Facility)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(m.Facility.name.ilike(like) | m.Facility.address.ilike(like) | m.Facility.district.ilike(like)
                          | (m.Facility.pincode == q.strip()))
    if kind:
        stmt = stmt.where(m.Facility.kind.in_(kind.split(",")))
    if state:
        stmt = stmt.where(m.Facility.state.ilike(state))
    if designated is not None:
        stmt = stmt.where(m.Facility.designated.is_(designated))
    stmt = stmt.order_by(m.Facility.designated.desc(), m.Facility.capacity.desc().nulls_last()).limit(limit)
    shelters = _shelters_by_facility(db)
    return [_dict(f, shelters) for f in db.scalars(stmt).all()]


@router.get("/stats")
def stats(db: Session = Depends(get_db)):
    rows = db.execute(select(m.Facility.kind, m.Facility.designated, func.count()).group_by(m.Facility.kind, m.Facility.designated)).all()
    by_state = db.execute(select(m.Facility.state, func.count()).group_by(m.Facility.state).order_by(func.count().desc()).limit(15)).all()
    return {"by_kind": [{"kind": k, "designated": d, "count": c} for k, d, c in rows],
            "by_state": [{"state": s or "unknown", "count": c} for s, c in by_state]}


@router.get("/in-zone")
def in_zone(limit: int = Query(800, le=5000), db: Session = Depends(get_db)):
    """What the active emergency's boundary contains: designated shelters, candidates and hospitals."""
    em = engine.active_emergency(db)
    if em is None or em.zone is None:
        raise HTTPException(409, "declare an emergency (draw its boundary) first")
    zones = engine.hazard_zones(db, em)
    shelters = _shelters_by_facility(db)
    inside = func.ST_Within(m.Facility.location, em.zone)
    counts = {k: c for k, c in db.execute(select(m.Facility.kind, func.count()).where(inside).group_by(m.Facility.kind)).all()}
    designated = db.scalar(select(func.count()).select_from(m.Facility).where(inside, m.Facility.designated.is_(True)))
    cap = db.scalar(select(func.coalesce(func.sum(m.Facility.capacity), 0)).where(inside, m.Facility.kind.in_(SHELTER_KINDS)))
    rows = db.scalars(select(m.Facility).where(inside).order_by(m.Facility.designated.desc(),
                                                                m.Facility.capacity.desc().nulls_last()).limit(limit)).all()
    items = [_dict(f, shelters, zones) for f in rows]
    return {"emergency": em.name, "counts": counts, "designated": designated, "candidate_capacity": cap,
            "hospitals": sum(counts.get(k, 0) for k in HOSPITAL_KINDS),
            "activated": sum(1 for i in items if i["shelter_id"]), "facilities": items, "truncated": len(rows) == limit}


# A building people can find and that is meant for crowds: a named school / college / hall, not a
# campus sub-block or a hospital wing (scripts/seed_fixed_shelters.py uses the same rule).
_WANT = ("school", "vidyalaya", "college", "hall", "kalyana", "bhavan", "mandapa", "community", "auditorium", "shelter", "relief")
_AVOID = ("hospital", "dental", "medical", "block", "building", "hostel", "lab", "research", "cell", "clinic")


def good_name(name: Optional[str]) -> bool:
    n = (name or "").lower()
    return len(n) >= 8 and any(w in n for w in _WANT) and not any(x in n for x in _AVOID)


def shelter_from(f: m.Facility, em: m.Emergency) -> m.Shelter:
    """An open shelter for a directory building: on an official list = a fixed (official) shelter,
    otherwise a building opened for this emergency only."""
    return m.Shelter(name=f.name or f.kind.replace("_", " ").title(), address=f.address or (f.district or ""),
                     pincode=f.pincode, location=f.location, capacity=max(f.capacity or 200, 20), contact_phone=None,
                     supplies={}, facility_id=f.id, status="open",
                     kind="official" if f.designated else "building", emergency_id=None if f.designated else em.id)


class ActivateIn(BaseModel):
    ids: list[int] = []
    designated: bool = False                       # every designated (official-list) facility inside the boundary
    kinds: list[str] = []                          # or: best candidates of these kinds ...
    min_capacity: int = 0
    limit: int = Field(default=0, ge=0, le=500)    # ... up to this many, largest first
    skip_hazard: bool = True                       # never open a shelter inside a HIGH/SEVERE zone


@router.post("/activate", dependencies=OFFICIAL)
def activate(body: ActivateIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    if em is None or em.zone is None:
        raise HTTPException(409, "declare an emergency first")
    zones = engine.hazard_zones(db, em)
    already = _shelters_by_facility(db)
    inside = func.ST_Within(m.Facility.location, em.zone)
    picked: list[m.Facility] = []
    if body.ids:
        picked += db.scalars(select(m.Facility).where(m.Facility.id.in_(body.ids))).all()
    if body.designated:
        picked += db.scalars(select(m.Facility).where(inside, m.Facility.designated.is_(True),
                                                      m.Facility.kind.in_(SHELTER_KINDS))).all()
    if body.kinds and body.limit:
        picked += db.scalars(select(m.Facility).where(inside, m.Facility.kind.in_(body.kinds),
                                                      func.coalesce(m.Facility.capacity, 0) >= body.min_capacity)
                             .order_by(m.Facility.capacity.desc().nulls_last()).limit(body.limit * 2)).all()
    made, skipped_hazard, reopened, touched = [], 0, 0, []
    for f in dict.fromkeys(picked):
        if f.kind in HOSPITAL_KINDS:
            continue
        loc = to_latlon(f.location)
        z = st.hazard_at(loc, zones)
        if body.skip_hazard and z is not None and z.severity >= UNSAFE:
            skipped_hazard += 1
            continue
        s = already.get(f.id)
        if s is not None:
            if s.status != "open":
                s.status = "open"
                reopened += 1
                touched.append(s)
            continue
        if body.kinds and body.limit and not body.ids and len(made) >= body.limit:
            break
        s = shelter_from(f, em)
        db.add(s)
        made.append(s)
    db.commit()
    if made or reopened:
        live.publish("shelter", {"activated": len(made)})
        bg.add_task(rebalance_in_background, f"{len(made)} shelters activated")
    return {"activated": len(made), "reopened": reopened, "skipped_in_hazard": skipped_hazard,
            "shelter_ids": [s.id for s in made + touched]}


class ManualIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    kind: str = Field(default="relief_centre", pattern="^(hospital|clinic|school|college|community_hall|marriage_hall|worship|cyclone_shelter|relief_centre|other)$")
    lat: float
    lon: float
    capacity: Optional[int] = Field(default=None, gt=0)
    address: str = ""
    pincode: Optional[str] = Field(default=None, pattern=r"^\d{6}$")
    phone: Optional[str] = None
    designated: bool = True


@router.post("", dependencies=OFFICIAL)
def add_facility(body: ManualIn, db: Session = Depends(get_db)):
    """An official adds a building to the fixed list (designated by default)."""
    f = m.Facility(source="manual", name=body.name, kind=body.kind, location=point_wkt(body.lat, body.lon),
                   capacity=body.capacity, capacity_basis="entered by an official" if body.capacity else "",
                   designated=body.designated, address=body.address, pincode=body.pincode, phone=body.phone)
    db.add(f)
    db.commit()
    return {"id": f.id}


class DesignateIn(BaseModel):
    designated: bool
    capacity: Optional[int] = Field(default=None, gt=0)


@router.patch("/{fid}", dependencies=OFFICIAL)
def designate(fid: int, body: DesignateIn, db: Session = Depends(get_db)):
    """Put a candidate on (or take it off) the official fixed list; optionally correct its capacity."""
    f = db.get(m.Facility, fid)
    if f is None:
        raise HTTPException(404)
    f.designated = body.designated
    if body.capacity:
        f.capacity, f.capacity_basis = body.capacity, "entered by an official"
    db.commit()
    return {"ok": True}
