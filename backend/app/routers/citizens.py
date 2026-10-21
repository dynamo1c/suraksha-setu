"""Citizen app API. All calls after registration send the X-Citizen-Token header."""
from __future__ import annotations

import asyncio
import secrets
import string
import time
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from ..services.geom import to_shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core.geo import point_in_polygon
from ..db import SessionLocal, get_db
from ..core import wire
from ..services import citizen_info, clock, engine, live, rescue, routing, scope, uplink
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
    # Personal details (docs/APP_PLAN.md). All optional so older app builds keep working.
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Optional[str] = Field(default=None, pattern=r"^(female|male|other|undisclosed)$")
    blood_group: Optional[str] = Field(default=None, pattern=r"^(A|B|AB|O)[+-]$")
    medical_notes: Optional[str] = Field(default=None, max_length=200)
    address: Optional[str] = Field(default=None, max_length=200)
    relation: Optional[str] = Field(default=None, max_length=20)
    emergency_contact_name: Optional[str] = Field(default=None, max_length=80)
    emergency_contact_phone: Optional[str] = Field(default=None, pattern=r"^[6-9]\d{9}$")
    home_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    home_lon: Optional[float] = Field(default=None, ge=-180, le=180)
    consent: bool = False                              # agreed to the in-app privacy promise
    skills: list[str] = []                             # core/shelter_ops.SKILLS keys (optional)
    volunteer: bool = False                            # willing to help at a shelter
    languages: Optional[str] = Field(default=None, max_length=80)


class MemberIn(BaseModel):
    """A household member without a smartphone (keypad phone): known by phone number for SMS."""
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(pattern=r"^[6-9]\d{9}$")
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Optional[str] = Field(default=None, pattern=r"^(female|male|other|undisclosed)$")
    relation: Optional[str] = Field(default=None, max_length=20)
    medical_notes: Optional[str] = Field(default=None, max_length=200)
    skills: list[str] = []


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
    # A fresh install registers again and counts packets from 0: an old seq would drop them all as duplicates.
    c.uplink_seq = 0
    for f in ("name", "language", "home_pincode", "elderly", "disabled", "pregnant", "smartphone", "age", "gender",
              "blood_group", "medical_notes", "address", "relation", "emergency_contact_name", "emergency_contact_phone",
              "home_lat", "home_lon"):
        setattr(c, f, getattr(body, f))
    if body.consent and c.consent_at is None:
        c.consent_at = clock.now()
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
    if body.skills or body.volunteer or body.languages:
        from ..services import shelter_ops
        shelter_ops.set_skills(db, c, body.skills, body.volunteer, body.languages)
    group = db.get(m.Group, c.group_id) if c.group_id else None
    return {"citizen_id": c.id, "token": c.token, "group_code": group.code if group else None}


@router.get("/profile")
def profile(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    g = db.get(m.Group, c.group_id) if c.group_id else None
    return {"id": c.id, "name": c.name, "phone": c.phone, "age": c.age, "gender": c.gender, "blood_group": c.blood_group,
            "medical_notes": c.medical_notes, "address": c.address, "home_pincode": c.home_pincode,
            "home_lat": c.home_lat, "home_lon": c.home_lon, "emergency_contact_name": c.emergency_contact_name,
            "emergency_contact_phone": c.emergency_contact_phone, "group_code": g.code if g else None,
            "group_name": g.name if g else None}


@router.get("/family")
def family(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    """The household: members, and during an emergency each one's status (safe / at shelter / help / ...)."""
    g = db.get(m.Group, c.group_id) if c.group_id else None
    em = engine.active_emergency(db)
    return {"code": g.code if g else None, "name": g.name if g else None,
            "emergency": em is not None, "members": citizen_info.family_statuses(db, c, em)}


@router.post("/family/members")
def add_member(body: MemberIn, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    """Register a keypad-phone member in the caller's household, so allocation keeps them together and
    their SMS (SAFE / HELP / SHELTER) is recognised. A phone already registered is refused."""
    if db.scalars(select(m.Citizen).where(m.Citizen.phone == body.phone)).first():
        raise HTTPException(409, "this phone number is already registered")
    if c.group_id is None:
        g = m.Group(code=_new_group_code(db), name=f"{c.name}'s family")
        db.add(g)
        db.flush()
        c.group_id = g.id
        db.add(c)
    x = m.Citizen(phone=body.phone, token=secrets.token_urlsafe(32), name=body.name, age=body.age, gender=body.gender,
                  relation=body.relation, medical_notes=body.medical_notes, smartphone=False, group_id=c.group_id,
                  home_pincode=c.home_pincode, home_lat=c.home_lat, home_lon=c.home_lon, added_by=c.id,
                  consent_at=clock.now() if c.consent_at else None)
    db.add(x)
    db.commit()
    if body.skills:
        from ..services import shelter_ops
        shelter_ops.set_skills(db, x, body.skills, None, None)
    live.publish("family", {"group_id": c.group_id})
    return {"id": x.id, "group_code": db.get(m.Group, c.group_id).code}


@router.delete("/family/members/{mid}")
def remove_member(mid: int, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    """Take a member out of the household (their record stays for the emergency log)."""
    x = db.get(m.Citizen, mid)
    if x is None or x.group_id is None or x.group_id != c.group_id or x.id == c.id:
        raise HTTPException(404, "not a member of your family")
    x.group_id = None
    db.commit()
    live.publish("family", {"group_id": c.group_id})
    return {"ok": True}


@router.get("/outlook")
def outlook(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180), db: Session = Depends(get_db)):
    """Home screen in one call (~1-2 KB): weather now + 3 days, area risk, nearest rivers, cyclone watch,
    alerts. Public (no personal data); the phone's position is used for this answer only, never stored."""
    return citizen_info.outlook(db, round(lat, 2), round(lon, 2))


@router.get("/area")
def area(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180), r_km: float = Query(15, gt=0, le=60),
         db: Session = Depends(get_db)):
    """Map layers around a place: hazard zones, road blocks, shelters with free places, flooded sensors,
    verified citizen reports. Rounded position = cache-friendly and nothing personal to log."""
    return citizen_info.area(db, round(lat, 2), round(lon, 2), r_km)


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
    return em.zone is None or engine._scope_test(em)(lat, lon)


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
    if stored and engine.assignment_for(db, em, c) is None:
        jobs.rebalance_soon("new household reporting")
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
async def wire_sync(request: Request, c: m.Citizen = Depends(current_citizen),
                    wait: int = Query(0, ge=0, le=55), v: Optional[int] = None):
    """Compact state (shelter, route as an encoded polyline, notice, family). Send If-None-Match with
    the last ETag: an unchanged state costs a bodiless 304.

    Long-poll (push without Firebase): with `wait=N&v=<state v the phone holds>` the answer is held
    until the state differs from `v` (an emergency declared, a reroute ...) or N seconds pass."""
    cid = c.id

    def compute() -> dict:
        with SessionLocal() as s:
            me = s.get(m.Citizen, cid)
            if me is None:                             # deleted while the phone was waiting (a DB reset)
                raise HTTPException(401, "unknown device token")
            return uplink.sync_state(s, me, engine.active_emergency(s))

    state = await run_in_threadpool(compute)
    if wait and v is not None and state["v"] == v:
        deadline, seen, seen_w = time.monotonic() + wait, live.phone_version(), live.woken(cid)
        last = 0.0
        while time.monotonic() < deadline and not await request.is_disconnected():
            await asyncio.sleep(0.5)
            # something changed somewhere: recompute, but at most every 2 s per waiting phone (a burst
            # of changes = one recompute; every waiting phone recomputing on every change is the cost)
            if (live.phone_version() != seen or live.woken(cid) != seen_w) and time.monotonic() - last >= 2.0:
                last = time.monotonic()                 # something changed somewhere: is it this phone's state?
                seen, seen_w = live.phone_version(), live.woken(cid)
                state = await run_in_threadpool(compute)
                if state["v"] != v:
                    break
    return state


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
    jobs.detect_soon(0.5)
    if engine.assignment_for(db, em, c) is None:
        jobs.rebalance_soon("SOS pressed with no shelter")
    return {"ok": True, "message": "Help request received. Stay on high ground. Keep your phone on."}


@router.post("/safe")
def safe(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    c.marked_safe_at = clock.now()
    rescue.on_safe(db, c, "app")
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
    db.flush()
    rescue.on_checkin(db, c)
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
    # Only this emergency's area (all of India's open shelters would be useless weight on the phone).
    shelters = [_shelter_dict(s) | {"kind": s.kind} for s in db.scalars(select(m.Shelter).where(
        m.Shelter.status == "open", scope.within(m.Shelter.location, em))).all()]
    blocked = [{"status": r.status, "area": to_geojson_polygon(r.area)}
               for r in db.scalars(select(m.RoadBlock).where(m.RoadBlock.status.in_(("blocked", "flooded")),
                                                              scope.within(m.RoadBlock.area, em))).all()]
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


# ---------- privacy (services/privacy.py) ----------

@router.get("/my-data")
def my_data(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    """Everything the server holds about this person."""
    from ..services import privacy
    return privacy.citizen_data(db, c)


@router.delete("/me")
def delete_me(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    """Right to erasure: the account and all its data. The app goes back to the welcome screen."""
    from ..services import privacy
    c = db.merge(c)
    return {"deleted": True, **privacy.delete_citizen(db, c)}
