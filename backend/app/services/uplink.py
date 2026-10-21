"""Wire v1 on the server: one handler for every transport (HTTP body, SMS text), and the compact
state a phone syncs. Format: core/wire.py, docs/WIRE_PROTOCOL.md."""
from __future__ import annotations

import json
import zlib
from typing import Optional

from .geom import to_shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import stranded as st
from ..core import wire
from ..core.geo import point_in_polygon
from . import clock, engine, jobs, live, memo, rescue
from .geom import point_wkt, to_latlon, to_ring
from .scope import SCOPE_M


_ZONE_LINES: dict = {}


def _zone_line(em: m.Emergency) -> str:
    """The boundary as a simplified encoded polyline, made once per emergency boundary (every waiting
    phone's state needs it; simplifying it each time was the biggest part of a sync)."""
    key = (em.id, hash(bytes(em.zone.data)) if hasattr(em.zone, "data") else str(em.zone))
    line = _ZONE_LINES.get(key)
    if line is None:
        ring = [[lon, lat] for lat, lon in to_ring(em.zone)]
        line = _ZONE_LINES[key] = wire.encode_polyline(wire.simplify(ring, 60) if len(ring) > 60 else ring)
        if len(_ZONE_LINES) > 64:
            _ZONE_LINES.pop(next(iter(_ZONE_LINES)))
    return line


def sync_state(db: Session, c: m.Citizen, em: Optional[m.Emergency]) -> dict:
    """What the phone needs to act, as small as possible. `v` is a checksum of the rest: the phone
    sends it back in every uplink and gets the state again only when it changed.

    Cached per phone until something city-wide or something for this person happens (live.phone_version
    / live.woken, set by services/wake.py) or 2 minutes pass (replay or real: time-based parts such as a
    family member's "at risk", an old notice shrinking): every packet and every long-poll wake asks for
    it, and rebuilding it is ~12 queries."""
    tag = (live.phone_version(), live.woken(c.id), em.id if em else None, int(clock.now().timestamp()) // 120)
    return memo.cached(("sync", c.id), 120, lambda: _sync_state(db, c, em), tag=tag, versioned=False)


def _sync_state(db: Session, c: m.Citizen, em: Optional[m.Emergency]) -> dict:
    s: dict = {"tr": em is not None}          # tracking on (only during a declared emergency)
    if em is not None:
        s["e"] = {"id": em.id, "n": em.name, "k": em.kind}
        if em.zone is not None:
            # The boundary, so the PHONE decides whether it is inside (its location never has to leave
            # it for that): emergency mode inside or within "m" metres, a notice elsewhere.
            s["e"]["z"] = _zone_line(em)
            s["e"]["m"] = SCOPE_M
        a = engine.assignment_for(db, em, c)
        if a and a.shelter_id:
            sh = db.get(m.Shelter, a.shelter_id)
            lat, lon = to_latlon(sh.location)
            s["sh"] = {"id": sh.id, "n": sh.name, "la": round(lat, 5), "lo": round(lon, 5), "ph": sh.contact_phone,
                       "st": sh.status, "k": sh.kind}
        if a and a.route is not None:
            s["r"] = {"d": round(a.route_m or 0), "t": round(a.route_s or 0),
                      "p": wire.encode_polyline([[x, y] for x, y in to_shape(a.route).coords]),
                      "sn": (a.route_streets or [])[:6]}
        if a and a.notice:
            s["nt"] = {"t": a.notice, "at": a.notice_at.isoformat() if a.notice_at else None}
        from .broadcast import citizen_state as broadcast_state
        bc = broadcast_state(db, c, em)          # broadcasts this person received (newest 3)
        if bc:
            s["bc"] = bc
        from .shelter_ops import citizen_state as shelter_state
        s.update(shelter_state(db, c, em))       # `in` = checked in at, `sr` = help asked of this person
        from .evacuation import citizen_state as evac_state
        evo = evac_state(db, c, em)              # an evacuation order this household has been told about
        if evo is not None:
            s["ev"] = evo
        t = rescue.citizen_state(db, c, em)      # the person's rescue: team, distance, question, thread
        if t is not None:
            s["t"] = t
        if c.group_id is not None:              # household statuses (only members, only during the emergency)
            from .citizen_info import family_statuses
            s["f"] = [{"n": x["name"], "s": x["s"], "sh": x["shelter"]} for x in family_statuses(db, c, em) if not x["me"]]
    s["v"] = zlib.crc32(json.dumps(s, sort_keys=True, separators=(",", ":")).encode()) & 0x7FFFFFFF
    return s


def handle(db: Session, c: m.Citizen, u: wire.Uplink, source: str) -> dict:
    """Store a packet (once), apply its flags and answer {a: ack seq, n: next fix in s, v, s?: state}."""
    em = engine.active_emergency(db)
    duplicate = u.seq != 0 and u.seq <= (c.uplink_seq or 0)
    stored, checkin = 0, None
    errors: list[str] = []
    c.last_via = "sms" if source == "sms" else "data"
    if duplicate and em is not None and u.fixes:
        # SMS arrive out of order: an older packet landing after a newer one still carries the only
        # copy of its fixes. Keep the ones not stored yet; its flags stay ignored (they are stale).
        have = set(db.scalars(select(m.Ping.sent_at).where(
            m.Ping.citizen_id == c.id, m.Ping.emergency_id == em.id,
            m.Ping.sent_at.in_([f.at for f in u.fixes]))).all())
        in_zone = engine._scope_test(em)
        for f in u.fixes:
            if f.at not in have and in_zone(f.lat, f.lon):
                engine.record_ping(db, em, c, f.lat, f.lon, u.battery_pct, f.at, source, commit=False)
                stored += 1
        db.commit()
        if stored:
            live.publish("ping_wire", {"citizen_id": c.id, "fixes": stored})
            if engine.assignment_for(db, em, c) is None:
                jobs.rebalance_soon("new household reporting")
    if not duplicate:
        if em is not None:
            in_zone = engine._scope_test(em)
            for f in u.fixes:
                if not (u.sos or in_zone(f.lat, f.lon)):
                    continue                          # privacy by design: inside emergency scope (+3km) or SOS
                ci = engine.record_ping(db, em, c, f.lat, f.lon, u.battery_pct, f.at, source, commit=False)
                checkin = checkin or ci
                stored += 1
            if u.sos:
                c.sos_at, c.sos_note = clock.now(), (f"[{source}] " + u.note) if u.note else f"[{source}]"
            if u.safe:
                c.marked_safe_at = clock.now()
                rescue.on_safe(db, c, source)
            if u.at_shelter and db.get(m.Shelter, u.at_shelter):
                db.add(m.CheckIn(emergency_id=em.id, citizen_id=c.id, shelter_id=u.at_shelter, method="confirm", at=clock.now()))
        report = _store_report(db, c, em, u, source) if u.report else None
        if em is not None:
            if checkin or u.at_shelter:
                rescue.on_checkin(db, c)             # a shelter check-in confirms a rescue waiting for it
            if stored:
                rescue.on_heard(db, c, em, clock.now(), sheltered=bool(checkin) or c.id in engine.checked_in(db, em))
            if u.reply or u.msg:
                errors = rescue.citizen_uplink(db, c, em, u, source)
        if u.seq:
            c.uplink_seq = u.seq
        db.add(c)
        db.commit()
        if em is not None:
            last = u.fixes[-1] if u.fixes else None
            if u.sos:
                live.publish("sos", {"citizen_id": c.id, "name": c.name, "note": u.note,
                                     "lat": last.lat if last else None, "lon": last.lon if last else None, "via": source})
                jobs.detect_soon(0.5)                # rescue task appears within half a second
            if u.safe:
                live.publish("safe", {"citizen_id": c.id, "via": source})
            if checkin or u.at_shelter:
                live.publish("checkin", {"citizen_id": c.id, "shelter_id": checkin.shelter_id if checkin else u.at_shelter})
            if stored or u.sos:
                live.publish("ping_wire", {"citizen_id": c.id, "fixes": stored})
                # First fix of a household with no shelter decision yet: place it within seconds.
                if engine.assignment_for(db, em, c) is None:
                    jobs.rebalance_soon("new household reporting")
        if report is not None:
            live.publish("report", {"id": report.id, "kind": report.kind, "via": source})

    state = sync_state(db, c, em)
    out = {"a": u.seq, "n": _next_ping(db, em, c, u), "v": state["v"]}
    if duplicate:
        out["dup"] = True
    if errors:
        out["e"] = errors
    if u.state_v != state["v"]:
        out["s"] = state
    return out


def _store_report(db: Session, c: m.Citizen, em: Optional[m.Emergency], u: wire.Uplink, source: str):
    """REPORT flag: what the person sees, at their newest fix (this packet's, else the last stored ping)."""
    if u.fixes:
        lat, lon = u.fixes[-1].lat, u.fixes[-1].lon
    else:
        last = db.scalars(select(m.Ping).where(m.Ping.citizen_id == c.id).order_by(m.Ping.sent_at.desc())).first()
        if last is None:
            return None                                # nowhere to put it on the map
        lat, lon = to_latlon(last.location)
    r = m.CitizenReport(emergency_id=em.id if em else None, citizen_id=c.id,
                        kind=wire.REPORT_KINDS.get(u.report, "other"), people=u.report_people,
                        note=(u.note or "")[:200], location=point_wkt(lat, lon), source=source, at=clock.now())
    db.add(r)
    db.flush()                                         # id now; committed with the rest of the packet
    return r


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
