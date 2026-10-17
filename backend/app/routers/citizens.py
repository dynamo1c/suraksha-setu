"""Citizen app API. All calls after registration send the X-Citizen-Token header."""
from __future__ import annotations

import secrets
import string
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from geoalchemy2.shape import to_shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.geo import point_in_polygon
from ..db import get_db
from ..core import wire
from ..services import clock, engine, live, routing, uplink
from ..services.geom import to_geojson_polygon, to_latlon, to_ring
from ..config import settings
from .common import EMERGENCY_CONTACTS, current_citizen

router = APIRouter(prefix="/api/citizens", tags=["citizen app"])


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(pattern=r"^[6-9]\d{9}$")          # Indian 10-digit mobile
    language: str = "en"
    home_pincode: Optional[str] = Field(default=None, pattern=r"^\d{6}$")
    group_code: Optional[str] = None                   # join an existing family group
    create_group: bool = False                         # or start a new one
    group_name: str = ""
    elderly: int = 0
    disabled: int = 0
    pregnant: int = 0
    smartphone: bool = True


class PingIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    battery_pct: Optional[int] = Field(default=None, ge=0, le=100)
    sent_at: Optional[datetime] = None                 # set for queued pings sent later


class SosIn(BaseModel):
    note: str = ""
    lat: Optional[float] = None
    lon: Optional[float] = None
    battery_pct: Optional[int] = None


def _new_group_code(db: Session) -> str:
    alphabet = string.ascii_uppercase.replace("O", "").replace("I", "") + "23456789"
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        if not db.scalars(select(m.Group).where(m.Group.code == code)).first():
            return code


@router.post("/register")
def register(body: RegisterIn, db: Session = Depends(get_db)):
    c = db.scalars(select(m.Citizen).where(m.Citizen.phone == body.phone)).first()
    if c is None:
        c = m.Citizen(phone=body.phone, token=secrets.token_urlsafe(32))
    for f in ("name", "language", "home_pincode", "elderly", "disabled", "pregnant", "smartphone"):
        setattr(c, f, getattr(body, f))
    if body.group_code:
        g = db.scalars(select(m.Group).where(m.Group.code == body.group_code.upper())).first()
        if not g:
            raise HTTPException(404, "group code not found")
        c.group_id = g.id
    elif body.create_group:
        g = m.Group(code=_new_group_code(db), name=body.group_name or f"{body.name}'s family")
        db.add(g)
        db.flush()
        c.group_id = g.id
    db.add(c)
    db.commit()
    group = db.get(m.Group, c.group_id) if c.group_id else None
    return {"citizen_id": c.id, "token": c.token, "group_code": group.code if group else None}


@router.post("/group/join/{code}")
def join_group(code: str, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    g = db.scalars(select(m.Group).where(m.Group.code == code.upper())).first()
    if not g:
        raise HTTPException(404, "group code not found")
    c.group_id = g.id
    db.add(c)
    db.commit()
    return {"group_code": g.code, "members": db.scalars(select(m.Citizen.name).where(m.Citizen.group_id == g.id)).all()}


def _shelter_dict(s: m.Shelter) -> dict:
    lat, lon = to_latlon(s.location)
    return {"id": s.id, "name": s.name, "address": s.address, "lat": lat, "lon": lon,
            "capacity": s.capacity, "status": s.status, "phone": s.contact_phone}


def _in_zone(em: m.Emergency, lat: float, lon: float) -> bool:
    return em.zone is None or point_in_polygon((lat, lon), to_ring(em.zone))


@router.get("/me")
def me(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    out = {"id": c.id, "name": c.name, "contacts": EMERGENCY_CONTACTS, "emergency": None, "shelter": None}
    if em:
        out["emergency"] = {"id": em.id, "name": em.name, "kind": em.kind, "declared_at": em.declared_at,
                            "zone": to_geojson_polygon(em.zone) if em.zone is not None else None}
        a = engine.assignment_for(db, em, c)
        if a and a.shelter_id:
            out["shelter"] = _shelter_dict(db.get(m.Shelter, a.shelter_id)) | {"distance_m": a.distance_m}
        out["route"] = assigned_route(a)
        out["notice"] = {"text": a.notice, "at": a.notice_at} if a and a.notice else None
    return out


def assigned_route(a) -> dict | None:
    """The walking route the household was given (kept current when roads on it are blocked)."""
    if a is None or a.route is None:
        return None
    return {"distance_m": a.route_m, "time_s": a.route_s, "updated_at": a.route_updated_at,
            "streets": a.route_streets or [],
            "line": {"type": "LineString", "coordinates": [[x, y] for x, y in to_shape(a.route).coords]}}


@router.post("/ping")
def ping(body: PingIn, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    return _accept_pings([body], c, db, source="app")


@router.post("/ping/batch")
def ping_batch(body: list[PingIn], c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    """Pings recorded while offline, uploaded once the connection returns."""
    return _accept_pings(body[-200:], c, db, source="queued")


def _accept_pings(pings: list[PingIn], c: m.Citizen, db: Session, source: str):
    em = engine.active_emergency(db)
    if not em:
        # Privacy by design: no emergency, no location storage.
        return {"stored": 0, "tracking": False}
    stored, checkin = 0, None
    for p in sorted(pings, key=lambda x: x.sent_at or clock.now()):
        if not _in_zone(em, p.lat, p.lon):
            continue
        ci = engine.record_ping(db, em, c, p.lat, p.lon, p.battery_pct, p.sent_at or clock.now(), source)
        stored += 1
        checkin = checkin or ci
    if checkin:
        live.publish("checkin", {"citizen_id": c.id, "shelter_id": checkin.shelter_id})
    return {"stored": stored, "tracking": True, "checked_in": bool(checkin),
            "next_ping_s": 15 * 60}


# ---------- Wire v1: the low-data link (core/wire.py, docs/WIRE_PROTOCOL.md) ----------

@router.post("/up")
async def wire_up(request: Request, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    """One Wire v1 uplink packet: queued fixes + SOS / SAFE / "I have reached" in ~10-150 bytes.

    Body: the raw bytes (Content-Type application/octet-stream) or the same bytes base64url
    (text/plain, as in an "S2 ..." SMS). Answer: {a: acked seq, n: seconds to the next fix,
    v: state version, s: new state only if the phone's state_v is stale}.
    """
    raw = await request.body()
    if len(raw) > 4096:
        raise HTTPException(413, "packet too large")
    try:
        data = raw if request.headers.get("content-type", "").startswith("application/octet-stream") else wire.b64d(raw.decode("ascii"))
        u = wire.decode_uplink(data)
    except (wire.WireError, UnicodeDecodeError) as e:
        raise HTTPException(400, f"bad Wire v1 packet: {e}") from None
    return await run_in_threadpool(uplink.handle, db, c, u, "app")     # DB work off the event loop


@router.get("/sync")
def wire_sync(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    """Compact state (shelter, route as an encoded polyline, notice). Send If-None-Match with the
    last ETag: an unchanged state costs a bodiless 304."""
    return uplink.sync_state(db, c, engine.active_emergency(db))


@router.post("/sos")
def sos(body: SosIn, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    if not em:
        raise HTTPException(409, "no active emergency; call 112")
    c.sos_at, c.sos_note = clock.now(), body.note
    db.add(c)
    if body.lat is not None and body.lon is not None:
        engine.record_ping(db, em, c, body.lat, body.lon, body.battery_pct, clock.now(), "app")
    db.commit()
    live.publish("sos", {"citizen_id": c.id, "name": c.name, "note": body.note, "lat": body.lat, "lon": body.lon})
    return {"ok": True, "message": "Help request received. Stay on high ground. Keep your phone on."}


@router.post("/safe")
def safe(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    c.marked_safe_at = clock.now()
    db.add(c)
    db.commit()
    live.publish("safe", {"citizen_id": c.id})
    return {"ok": True}


@router.post("/checkin/confirm/{shelter_id}")
def confirm_checkin(shelter_id: int, c: m.Citizen = Depends(current_citizen),
                    db: Session = Depends(get_db)):
    """Answer to the app's 'Have you reached the shelter?' prompt."""
    em = engine.active_emergency(db)
    if not em or not db.get(m.Shelter, shelter_id):
        raise HTTPException(404, "no active emergency or shelter")
    db.add(m.CheckIn(emergency_id=em.id, citizen_id=c.id, shelter_id=shelter_id, method="confirm", at=clock.now()))
    db.commit()
    live.publish("checkin", {"citizen_id": c.id, "shelter_id": shelter_id})
    return {"ok": True}


@router.get("/route")
def my_route(lat: float, lon: float, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    a = engine.assignment_for(db, em, c) if em else None
    if not a or not a.shelter_id:
        raise HTTPException(404, "no shelter assigned yet")
    s = db.get(m.Shelter, a.shelter_id)
    r = routing.route((lat, lon), to_latlon(s.location), engine.blocked_areas(db))
    if r is None:
        raise HTTPException(409, "no safe route right now; stay on high ground and press HELP if in danger")
    return {"shelter": _shelter_dict(s), **r}


@router.get("/offline-pack")
def offline_pack(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    """Everything emergency mode needs with zero network. The app downloads this when a warning is issued."""
    em = engine.active_emergency(db)
    shelters = [_shelter_dict(s) for s in db.scalars(select(m.Shelter).where(m.Shelter.status == "open")).all()]
    blocked = [{"status": r.status, "area": to_geojson_polygon(r.area)}
               for r in db.scalars(select(m.RoadBlock).where(m.RoadBlock.status.in_(("blocked", "flooded")))).all()]
    pack = {"generated_at": clock.now(), "contacts": EMERGENCY_CONTACTS, "shelters": shelters,
            "blocked": blocked, "sms_gateway": settings.sms_gateway_number or None, "emergency": None, "assigned_shelter_id": None,
            "hazards": []}
    if em:
        pack["emergency"] = {"id": em.id, "name": em.name, "kind": em.kind}
        pack["hazards"] = [{"kind": z.kind, "severity": z.severity, "area": to_geojson_polygon(z.area)}
                           for z in db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id)).all()]
        a = engine.assignment_for(db, em, c)
        pack["assigned_shelter_id"] = a.shelter_id if a else None
        pack["route"] = assigned_route(a)
        pack["notice"] = {"text": a.notice, "at": a.notice_at} if a and a.notice else None
    return pack
