"""Wire v1 on the server: one handler for every transport (HTTP body, SMS text), and the compact
state a phone syncs. Format: core/wire.py, docs/WIRE_PROTOCOL.md."""
from __future__ import annotations

import json
import zlib
from typing import Optional

from geoalchemy2.shape import to_shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import stranded as st
from ..core import wire
from ..core.geo import point_in_polygon
from . import clock, engine, live
from .geom import to_latlon, to_ring


def sync_state(db: Session, c: m.Citizen, em: Optional[m.Emergency]) -> dict:
    """What the phone needs to act, as small as possible. `v` is a checksum of the rest: the phone
    sends it back in every uplink and gets the state again only when it changed."""
    s: dict = {"tr": em is not None}          # tracking on (only during a declared emergency)
    if em is not None:
        s["e"] = {"id": em.id, "n": em.name, "k": em.kind}
        a = engine.assignment_for(db, em, c)
        if a and a.shelter_id:
            sh = db.get(m.Shelter, a.shelter_id)
            lat, lon = to_latlon(sh.location)
            s["sh"] = {"id": sh.id, "n": sh.name, "la": round(lat, 5), "lo": round(lon, 5), "ph": sh.contact_phone,
                       "st": sh.status}
        if a and a.route is not None:
            s["r"] = {"d": round(a.route_m or 0), "t": round(a.route_s or 0),
                      "p": wire.encode_polyline([[x, y] for x, y in to_shape(a.route).coords]),
                      "sn": (a.route_streets or [])[:6]}
        if a and a.notice:
            s["nt"] = {"t": a.notice, "at": a.notice_at.isoformat() if a.notice_at else None}
    s["v"] = zlib.crc32(json.dumps(s, sort_keys=True, separators=(",", ":")).encode()) & 0x7FFFFFFF
    return s


def handle(db: Session, c: m.Citizen, u: wire.Uplink, source: str) -> dict:
    """Store a packet (once), apply its flags and answer {a: ack seq, n: next fix in s, v, s?: state}."""
    em = engine.active_emergency(db)
    duplicate = u.seq != 0 and u.seq <= (c.uplink_seq or 0)
    stored, checkin = 0, None
    if not duplicate:
        if em is not None:
            ring = to_ring(em.zone) if em.zone is not None else None
            for f in u.fixes:
                if ring is not None and not point_in_polygon((f.lat, f.lon), ring):
                    continue                          # privacy by design: only inside the emergency zone
                ci = engine.record_ping(db, em, c, f.lat, f.lon, u.battery_pct, f.at, source, commit=False)
                checkin = checkin or ci
                stored += 1
            if u.sos:
                c.sos_at, c.sos_note = clock.now(), (f"[{source}] " + u.note) if u.note else f"[{source}]"
            if u.safe:
                c.marked_safe_at = clock.now()
            if u.at_shelter and db.get(m.Shelter, u.at_shelter):
                db.add(m.CheckIn(emergency_id=em.id, citizen_id=c.id, shelter_id=u.at_shelter, method="confirm", at=clock.now()))
        if u.seq:
            c.uplink_seq = u.seq
        db.add(c)
        db.commit()
        if em is not None:
            last = u.fixes[-1] if u.fixes else None
            if u.sos:
                live.publish("sos", {"citizen_id": c.id, "name": c.name, "note": u.note,
                                     "lat": last.lat if last else None, "lon": last.lon if last else None, "via": source})
            if u.safe:
                live.publish("safe", {"citizen_id": c.id, "via": source})
            if checkin or u.at_shelter:
                live.publish("checkin", {"citizen_id": c.id, "shelter_id": checkin.shelter_id if checkin else u.at_shelter})
            if stored:
                live.publish("ping_wire", {"citizen_id": c.id, "fixes": stored})

    state = sync_state(db, c, em)
    out = {"a": u.seq, "n": _next_ping(db, em, c, u), "v": state["v"]}
    if duplicate:
        out["dup"] = True
    if u.state_v != state["v"]:
        out["s"] = state
    return out


def _next_ping(db: Session, em: Optional[m.Emergency], c: m.Citizen, u: wire.Uplink) -> int:
    if em is None:
        return 0                                       # no emergency: do not report location at all
    people, assess = engine.assessments_now(db, em)
    a = assess.get(str(c.id))
    last = u.fixes[-1] if u.fixes else None
    zones = engine.hazard_zones(db, em)
    in_hazard = bool(last and st.hazard_at((last.lat, last.lon), zones))
    inside = c.id in engine.checked_in(db, em)
    return wire.next_ping_s(a.status if a else "OK", in_hazard, inside, u.battery_pct)


def citizen_by_phone(db: Session, phone: str) -> Optional[m.Citizen]:
    return db.scalars(select(m.Citizen).where(m.Citizen.phone == phone)).first()
