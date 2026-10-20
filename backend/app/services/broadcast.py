"""Broadcast messages: to everyone in an area, a shelter, the teams, people not heard from ...

App phones on data get it in their sync state (`bc`, live by long-poll) and confirm when they showed
it; phones last heard by SMS and keypad phones get an SMS (the allow-list and age limits of the
gateway still apply). Rescue texts always go before broadcast texts (sms_outbox.priority).
"""
from __future__ import annotations

from typing import Optional

from shapely.geometry import Point, Polygon
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..config import settings
from ..core import sms_cost
from . import clock, engine, live, rescue
from .geom import to_shape

BROADCAST_PRIORITY = -10            # below rescue (0): the gateway sends rescue texts first
TARGETS = ("all", "zone", "area", "shelter", "teams", "no_contact", "no_shelter")
TEMPLATES = [
    {"key": "evacuate", "label": "Evacuate now", "text": "EVACUATE NOW: water is rising in your area. Go to your assigned shelter. Help the elderly. Reply SAFE when you arrive."},
    {"key": "indoors", "label": "Stay indoors", "text": "Cyclone warning: stay indoors, away from windows. Keep your phone charged. Do not go near rivers or the sea."},
    {"key": "food", "label": "Food / water at shelter", "text": "Food and drinking water are being given at your shelter now. Bring your family code."},
    {"key": "medical", "label": "Medical camp", "text": "A medical camp is open at your shelter. Pregnant women, elderly and injured people first."},
    {"key": "allclear", "label": "All clear", "text": "ALL CLEAR: the danger has passed in your area. Return home carefully; avoid fallen wires and flood water."},
]


def recipients(db: Session, em: m.Emergency, target: str, zone_id: Optional[int] = None, area: Optional[list] = None,
               shelter_id: Optional[int] = None) -> list[m.Citizen]:
    """Who a broadcast reaches. Location = newest fix in this emergency, else the consented home pin."""
    if target == "teams":
        return []
    people, assess = engine.assessments_now(db, em)
    seen = {int(p.id): p for p in people}
    em_shape = to_shape(em.zone) if em.zone is not None else None
    cits = [c for c in db.scalars(select(m.Citizen).where(m.Citizen.id.in_(list(seen) or [-1]) |
                                                          (m.Citizen.consent_at.is_not(None) & m.Citizen.home_lat.is_not(None)))).all()
            # heard from during this emergency, or (consented) home inside its area
            if c.id in seen or (em_shape is not None and em_shape.contains(Point(c.home_lon, c.home_lat)))]
    if target == "shelter":
        inside = {c for c, s in engine.checked_in(db, em).items() if s == shelter_id}
        return [c for c in cits if c.id in inside]
    if target == "no_contact":
        return [c for c in cits if c.id not in seen or seen[c.id].last_ping_at is None]
    if target == "no_shelter":
        sheltered = set(engine.checked_in(db, em))
        assigned = {a.unit_key for a in db.scalars(select(m.Assignment).where(m.Assignment.emergency_id == em.id,
                                                                              m.Assignment.shelter_id.is_not(None))).all()}
        return [c for c in cits if c.id not in sheltered and engine.unit_key(c) not in assigned]
    shape = None
    if target == "zone" and zone_id:
        z = db.get(m.HazardZone, zone_id)
        shape = to_shape(z.area) if z else None
    elif target == "area" and area:
        shape = Polygon([(lon, lat) for lat, lon in area])
    if target in ("zone", "area"):
        if shape is None:
            return []
        out = []
        for c in cits:
            loc = seen[c.id].last_location if c.id in seen and seen[c.id].last_location else \
                ((c.home_lat, c.home_lon) if c.home_lat is not None else None)
            if loc is not None and shape.contains(Point(loc[1], loc[0])):
                out.append(c)
        return out
    return cits                                                    # all


def channel(c: m.Citizen) -> str:
    return "sms" if (not c.smartphone or c.last_via == "sms") else "app"


def preview(db: Session, em: m.Emergency, target: str, text: str, **kw) -> dict:
    from ..routers.gateway import _allowed                       # the gateway's own rule for who may be texted
    people = recipients(db, em, target, **kw)
    sms = [c for c in people if channel(c) == "sms"]
    sms_ok = [c for c in sms if c.phone and _allowed(db, c.phone)]
    teams = db.scalar(select(func.count(m.TeamMember.id)).where(m.TeamMember.revoked.is_(False))) if target == "teams" else 0
    per = sms_cost.parts(text)
    total = per * len(sms_ok)
    gws = db.scalar(select(func.count(func.distinct(m.SmsOutbox.claimed_by))).where(m.SmsOutbox.claimed_by.is_not(None))) or 1
    warnings = []
    if sms_cost.encoding(text) == "UCS-2":
        warnings.append(f"Not plain English letters: each SMS holds 70 characters, so this costs {per} SMS per phone.")
    if total > sms_cost.ANDROID_LIMIT_PER_30MIN:
        warnings.append(f"{total} SMS: more than Android's default {sms_cost.ANDROID_LIMIT_PER_30MIN} per 30 min per gateway phone. "
                        "Raise the gateway phone's SMS limit, or add gateway phones.")
    if len(sms) > len(sms_ok):
        warnings.append(f"{len(sms) - len(sms_ok)} SMS phone(s) not on the gateway's allow-list: they will not be texted.")
    return {"recipients": len(people), "app": len(people) - len(sms), "sms": len(sms_ok), "sms_blocked": len(sms) - len(sms_ok),
            "teams": teams, "encoding": sms_cost.encoding(text), "sms_parts_each": per, "sms_total": total,
            "est_cost_inr": round(total * settings.sms_cost_inr, 2), "est_minutes": sms_cost.send_minutes(total, gws),
            "warnings": warnings}


def send(db: Session, em: m.Emergency, target: str, text: str, level: str = "info", by: str = "official", **kw) -> m.Broadcast:
    now = clock.now()
    people = recipients(db, em, target, **kw)
    b = m.Broadcast(emergency_id=em.id, target=target, target_ref=kw.get("zone_id") or kw.get("shelter_id"),
                    text=text.strip()[:480], level=level, at=now, by=by, recipients=len(people))
    db.add(b)
    db.flush()
    sms = 0
    for c in people:
        ch = channel(c)
        db.add(m.BroadcastRecipient(broadcast_id=b.id, citizen_id=c.id, channel=ch))
        if ch == "sms" and c.phone and not c.sim:          # simulated demo people are never texted
            db.add(m.SmsOutbox(at=now, phone=c.phone, body=b.text[:320], citizen_id=c.id, priority=BROADCAST_PRIORITY,
                               broadcast_id=b.id))
            sms += 1
    b.sms = sms
    if target == "teams":
        for t in db.scalars(select(m.Team)).all():
            rescue.post_message(db, "cc", None, "Command center", b.text, "data", team_id=t.id)
    db.commit()
    live.publish("broadcast", {"id": b.id})
    return b


def citizen_state(db: Session, c: m.Citizen, em: m.Emergency) -> Optional[list]:
    """`bc`: the newest broadcasts this person received (the last 3, newest first)."""
    rows = db.execute(select(m.Broadcast).join(m.BroadcastRecipient, m.BroadcastRecipient.broadcast_id == m.Broadcast.id)
                      .where(m.Broadcast.emergency_id == em.id, m.BroadcastRecipient.citizen_id == c.id)
                      .order_by(m.Broadcast.at.desc()).limit(3)).scalars().all()
    return [{"id": b.id, "l": b.level, "x": b.text, "at": b.at.isoformat()} for b in rows] or None


def mark_seen(db: Session, c: m.Citizen, bid: int) -> bool:
    r = db.scalars(select(m.BroadcastRecipient).where(m.BroadcastRecipient.broadcast_id == bid,
                                                      m.BroadcastRecipient.citizen_id == c.id)).first()
    if r is None:
        return False
    if r.seen_at is None:
        r.seen_at = clock.now()
        db.commit()
    return True


def history(db: Session, em: m.Emergency) -> list[dict]:
    out = []
    for b in db.scalars(select(m.Broadcast).where(m.Broadcast.emergency_id == em.id).order_by(m.Broadcast.at.desc()).limit(30)).all():
        app_n, seen = db.execute(select(func.count(m.BroadcastRecipient.id), func.count(m.BroadcastRecipient.seen_at))
                                 .where(m.BroadcastRecipient.broadcast_id == b.id, m.BroadcastRecipient.channel == "app")).one()
        sms = dict(db.execute(select(m.SmsOutbox.status, func.count()).where(m.SmsOutbox.broadcast_id == b.id)
                              .group_by(m.SmsOutbox.status)).all())
        out.append({"id": b.id, "target": b.target, "target_ref": b.target_ref, "text": b.text, "level": b.level, "at": b.at,
                    "recipients": b.recipients, "app": app_n, "seen": seen, "sms": sms})
    return out
