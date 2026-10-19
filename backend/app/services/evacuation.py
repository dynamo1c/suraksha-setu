"""Evacuation orders: forecast outlook per area, orders officials issue, per-household leave-by
times and warning waves, and the progress of each order (core/evacuation.py holds the rules)."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Optional

from shapely.geometry import Point
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import evacuation as ev
from ..core.geo import haversine_m
from . import clock, engine, live, live_feeds, rescue, scenario
from .geom import point_wkt, to_latlon, to_shape

log = logging.getLogger(__name__)

MOVED_M = 300                 # a fix this far from where the household was = it is moving
LATE_GRACE = timedelta(minutes=15)   # "late" only this long after the leave-by time
WHOLE_AREA = 0                # zone id for "the whole emergency area" (when no hazard zone is drawn)
_live_cache: dict = {}
LIVE_TTL_S = 30 * 60


def _ist(t: datetime) -> str:
    return (t + timedelta(hours=5, minutes=30)).strftime("%H:%M")


# ---------- forecast inputs ----------

def _replay_hours(db: Session, lat: float, lon: float, now: datetime) -> list[ev.Hour]:
    region = scenario.region()
    pts = db.scalars(select(m.WeatherPoint).where(m.WeatherPoint.region == region)).all()
    if not pts:
        return []
    p = min(pts, key=lambda q: haversine_m((lat, lon), to_latlon(q.location)))
    rows = db.scalars(select(m.WeatherObs).where(m.WeatherObs.point_id == p.id, m.WeatherObs.at > now - timedelta(hours=24),
                                                 m.WeatherObs.at <= now + timedelta(hours=ev.HORIZON_H))).all()
    return [ev.Hour(r.at, r.precip_mm or 0.0, r.gust_kmh or 0.0) for r in rows]


def _replay_rivers(db: Session, lat: float, lon: float, now: datetime) -> list[ev.RiverDay]:
    out = []
    for r in db.scalars(select(m.RiverPoint).where(m.RiverPoint.region == scenario.region())).all():
        d = haversine_m((lat, lon), to_latlon(r.location))
        if d > 8000 or not r.normal_m3s:
            continue
        for o in db.scalars(select(m.RiverObs).where(m.RiverObs.river_id == r.id, m.RiverObs.at <= now + timedelta(days=1),
                                                     m.RiverObs.at > now - timedelta(days=1))).all():
            if o.discharge_m3s is not None:
                out.append(ev.RiverDay(o.at, o.discharge_m3s / r.normal_m3s, r.name, d))
    return out


def _live_hours(lat: float, lon: float) -> list[ev.Hour]:
    key = (round(lat, 1), round(lon, 1))
    hit = _live_cache.get(key)
    if hit and time.time() - hit[0] < LIVE_TTL_S:
        return hit[1]
    try:
        d = live_feeds._get(live_feeds.FORECAST_URL, {
            "latitude": key[0], "longitude": key[1], "hourly": "precipitation,wind_gusts_10m",
            "past_days": 1, "forecast_days": 2, "timezone": "GMT"}, attempts=1)
        h = d["hourly"]
        from datetime import timezone
        hours = [ev.Hour(datetime.fromisoformat(t).replace(tzinfo=timezone.utc) + timedelta(hours=1), p or 0.0, g or 0.0)
                 for t, p, g in zip(h["time"], h["precipitation"], h["wind_gusts_10m"])]
    except Exception as e:                                     # noqa: BLE001 - no forecast = no outlook
        log.warning("evacuation forecast failed: %s", str(e)[:200])
        return hit[1] if hit else []
    _live_cache[key] = (time.time(), hours)
    return hours


def _live_rivers(lat: float, lon: float) -> list[ev.RiverDay]:
    from datetime import timezone
    out = []
    for g in live_feeds.overview().get("gauges") or []:
        d = haversine_m((lat, lon), (g["lat"], g["lon"]))
        if d > 8000 or not g.get("normal_discharge_cms"):
            continue
        for x in g.get("forecast_7d", [])[:2]:
            if x.get("discharge_cms") is not None:
                day = datetime.fromisoformat(x["date"]).replace(tzinfo=timezone.utc)
                out.append(ev.RiverDay(day, x["discharge_cms"] / g["normal_discharge_cms"], g["name"], d))
    return out


# ---------- areas and households ----------

def areas(db: Session, em: m.Emergency) -> list[dict]:
    """The hazard zones of the emergency, or the whole area when none is drawn."""
    zs = db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id).order_by(m.HazardZone.id)).all()
    if zs:
        return [{"id": z.id, "name": z.name or f"Zone {z.id}", "kind": z.kind, "severity": z.severity, "shape": to_shape(z.area)}
                for z in zs]
    return [{"id": WHOLE_AREA, "name": em.name, "kind": em.kind, "severity": 0.0, "shape": to_shape(em.zone)}]


def households(db: Session, em: m.Emergency, shape) -> list[dict]:
    """Households with someone inside `shape`: by their newest fix in this emergency, else (consented)
    home pin. Each with its members, whether it has elderly / disabled / pregnant people, its shelter."""
    people, _ = engine.assessments_now(db, em)
    where = {int(p.id): p.last_location for p in people if p.last_location is not None}
    cits = db.scalars(select(m.Citizen)).all()
    units: dict[str, dict] = {}
    for c in cits:
        loc = where.get(c.id) or ((c.home_lat, c.home_lon) if c.home_lat is not None and c.consent_at else None)
        if loc is None or not shape.contains(Point(loc[1], loc[0])):
            continue
        u = units.setdefault(engine.unit_key(c), {"unit": engine.unit_key(c), "members": [], "vulnerable": False, "where": loc})
        u["members"].append(c)
        u["vulnerable"] |= bool((c.elderly or 0) + (c.disabled or 0) + (c.pregnant or 0))
    for u in units.values():
        a = db.scalars(select(m.Assignment).where(m.Assignment.emergency_id == em.id, m.Assignment.unit_key == u["unit"])).first()
        u["shelter_id"] = a.shelter_id if a else None
        u["travel_s"] = a.route_s if a and a.route_s else None
        u["distance_m"] = a.route_m if a and a.route_m else (a.distance_m if a else None)
    return list(units.values())


def outlook_for(db: Session, em: m.Emergency, area: dict, now: datetime) -> ev.Outlook:
    c = area["shape"].representative_point()
    lat, lon = c.y, c.x
    if scenario.region() is not None:
        hours, rivers = _replay_hours(db, lat, lon, now), _replay_rivers(db, lat, lon, now)
    else:
        hours, rivers = _live_hours(lat, lon), _live_rivers(lat, lon)
    return ev.decide(ev.project(hours, now, rivers), now, area["severity"] if area["kind"] in ("flood", "surge") else 0.0)


# ---------- orders ----------

def _text(order: m.EvacOrder, n: m.EvacNotice, db: Session, now: datetime) -> str:
    sh = db.get(m.Shelter, n.shelter_id) if n.shelter_id else None
    where = f"{sh.name.replace('DEMO ', '')}" if sh else "your nearest shelter"
    dist = f" ({n.distance_m / 1000:.1f} km)" if n.distance_m else ""
    lb = "NOW" if n.leave_by <= now + timedelta(minutes=2) else f"by {_ist(n.leave_by)}"
    soon = order.impact_at and order.impact_at > now + timedelta(minutes=5)
    if order.level == "EVACUATE":
        t = f"EVACUATE: {order.zone_name}: {f'flooding expected by {_ist(order.impact_at)}' if soon else 'danger now'}. Leave {lb} for {where}{dist}. Reply SAFE when you arrive."
    else:
        t = f"PREPARE TO LEAVE: {order.zone_name}: {f'danger expected by {_ist(order.impact_at)}' if soon else 'danger now'}. Pack your go-bag. Be ready to leave {lb} for {where}{dist}."
    return t[:300]


def issue(db: Session, em: m.Emergency, zone_id: int, level: str, by: str = "official") -> m.EvacOrder:
    now = clock.now()
    area = next(a for a in areas(db, em) if a["id"] == zone_id)
    o = outlook_for(db, em, area, now)
    impact = o.impact_at or o.high_at or (now + timedelta(hours=6))
    hh = households(db, em, area["shape"])
    order = m.EvacOrder(emergency_id=em.id, hazard_zone_id=zone_id or None, zone_name=area["name"], level=level,
                        impact_at=impact, issued_at=now, issued_by=by, reasons=o.reasons[:5], status="active",
                        households=len(hh), people=sum(len(u["members"]) for u in hh))
    db.add(order)
    db.flush()
    for u in hh:
        lb = ev.leave_by(impact, u["travel_s"], u["vulnerable"], now)
        db.add(m.EvacNotice(order_id=order.id, unit_key=u["unit"], citizen_ids=[c.id for c in u["members"]],
                            vulnerable=u["vulnerable"], leave_by=lb, wave_at=ev.wave_time(now, u["vulnerable"], lb),
                            shelter_id=u["shelter_id"], travel_s=u["travel_s"], distance_m=u["distance_m"],
                            home_lat=u["where"][0], home_lon=u["where"][1]))
    db.flush()
    send_due(db, now)
    db.commit()
    live.publish("evacuation", {"order": order.id, "level": level})
    return order


def send_due(db: Session, now: Optional[datetime] = None) -> int:
    """Tell the households whose wave time has come: app state (long-poll) + SMS for SMS / keypad phones."""
    now = now or clock.now()
    sent = 0
    rows = db.execute(select(m.EvacNotice, m.EvacOrder).join(m.EvacOrder, m.EvacOrder.id == m.EvacNotice.order_id)
                      .where(m.EvacOrder.status == "active", m.EvacNotice.notified_at.is_(None),
                             m.EvacNotice.wave_at <= now)).all()
    for n, order in rows:
        text = _text(order, n, db, now)
        for c in db.scalars(select(m.Citizen).where(m.Citizen.id.in_(n.citizen_ids or [-1]))).all():
            rescue._text_citizen(db, c, text, force=not c.smartphone)
        n.notified_at = now
        sent += 1
    if sent:
        db.flush()
        live.publish("evacuation", {"sent": sent})
    return sent


def tick(db: Session) -> int:
    """From the detector loop: wave 2 when its time comes."""
    n = send_due(db)
    if n:
        db.commit()
    return n


def citizen_state(db: Session, c: m.Citizen, em: m.Emergency) -> Optional[dict]:
    """`ev` in the phone's sync state: the newest active order this household has been told about."""
    unit = engine.unit_key(c)
    row = db.execute(select(m.EvacNotice, m.EvacOrder).join(m.EvacOrder, m.EvacOrder.id == m.EvacNotice.order_id)
                     .where(m.EvacOrder.emergency_id == em.id, m.EvacOrder.status == "active",
                            m.EvacNotice.unit_key == unit, m.EvacNotice.notified_at.is_not(None))
                     .order_by(m.EvacOrder.issued_at.desc())).first()
    if row is None:
        return None
    n, order = row
    return {"id": order.id, "l": order.level, "z": order.zone_name, "lb": n.leave_by.isoformat(),
            "ia": order.impact_at.isoformat() if order.impact_at else None,
            "m": _text(order, n, db, n.notified_at or order.issued_at), "v": bool(n.vulnerable)}


def progress(db: Session, order: m.EvacOrder, now: Optional[datetime] = None) -> dict:
    """Each household: sheltered, safe, moving, not yet (before its leave-by) or late."""
    now = now or clock.now()
    notices = db.scalars(select(m.EvacNotice).where(m.EvacNotice.order_id == order.id)).all()
    ids = [cid for n in notices for cid in (n.citizen_ids or [])]
    checked = set(db.scalars(select(m.CheckIn.citizen_id).where(m.CheckIn.citizen_id.in_(ids or [-1]),
                                                                m.CheckIn.at >= order.issued_at, m.CheckIn.at <= now)).all())
    safe = set(db.scalars(select(m.Citizen.id).where(m.Citizen.id.in_(ids or [-1]), m.Citizen.marked_safe_at >= order.issued_at,
                                                     m.Citizen.marked_safe_at <= now)).all())
    newest = {}
    for cid, loc, at in db.execute(select(m.Ping.citizen_id, m.Ping.location, m.Ping.sent_at).distinct(m.Ping.citizen_id)
                                   .where(m.Ping.citizen_id.in_(ids or [-1]), m.Ping.sent_at >= order.issued_at, m.Ping.sent_at <= now)
                                   .order_by(m.Ping.citizen_id, m.Ping.sent_at.desc())).all():
        newest[cid] = to_latlon(loc)
    counts = {"sheltered": 0, "safe": 0, "moving": 0, "waiting": 0, "late": 0, "not_told": 0}
    late = []
    for n in notices:
        cids = n.citizen_ids or []
        if any(c in checked for c in cids):
            st = "sheltered"
        elif any(c in safe for c in cids):
            st = "safe"
        elif any(c in newest and haversine_m(newest[c], (n.home_lat, n.home_lon)) > MOVED_M for c in cids):
            st = "moving"
        elif n.notified_at is None:
            st = "not_told"
        elif now > n.leave_by + LATE_GRACE:
            st = "late"
        else:
            st = "waiting"
        counts[st] += 1
        if st == "late":
            late.append({"unit": n.unit_key, "people": len(cids), "vulnerable": n.vulnerable, "leave_by": n.leave_by,
                         "task_id": n.task_id})
    total = len(notices)
    done = counts["sheltered"] + counts["safe"]
    return {"total": total, **counts, "done_pct": round(100 * done / total) if total else 0,
            "moving_pct": round(100 * (done + counts["moving"]) / total) if total else 0, "late_list": late[:50]}


def follow_up(db: Session, order: m.EvacOrder) -> list[int]:
    """A check task in the rescue queue for every household still at home after its leave-by."""
    now = clock.now()
    p = progress(db, order, now)
    made = []
    for row in p["late_list"]:
        n = db.scalars(select(m.EvacNotice).where(m.EvacNotice.order_id == order.id, m.EvacNotice.unit_key == row["unit"])).first()
        if n is None or n.task_id:
            continue
        t = m.RescueTask(emergency_id=order.emergency_id, kind="evac", status="open", created_at=now, updated_at=now,
                         location=point_wkt(n.home_lat, n.home_lon), citizen_ids=list(n.citizen_ids or []),
                         priority=60 + (20 if n.vulnerable else 0) + 5 * len(n.citizen_ids or []), max_score=60,
                         reasons=[f"did not leave after the {order.level.lower()} order for {order.zone_name}",
                                  f"leave-by {_ist(n.leave_by)} passed"] + (["elderly / disabled / pregnant member"] if n.vulnerable else []),
                         outage_area=False, teams=1)
        db.add(t)
        db.flush()
        rescue.event(db, t, "official", None, "created", order=order.id)
        n.task_id = t.id
        made.append(t.id)
    db.commit()
    if made:
        live.publish("rescue", {"tasks": made})
    return made


def overview(db: Session, em: m.Emergency) -> dict:
    now = clock.now()
    orders = db.scalars(select(m.EvacOrder).where(m.EvacOrder.emergency_id == em.id).order_by(m.EvacOrder.issued_at.desc())).all()
    out_zones = []
    for a in areas(db, em):
        o = outlook_for(db, em, a, now)
        hh = households(db, em, a["shape"])
        impact = o.impact_at or o.high_at
        lbs = [ev.leave_by(impact, u["travel_s"], u["vulnerable"], now) for u in hh] if impact else []
        active = next((x for x in orders if x.status == "active" and (x.hazard_zone_id or 0) == a["id"]), None)
        out_zones.append({
            "id": a["id"], "name": a["name"], "kind": a["kind"], "severity": a["severity"], "level": o.level,
            "impact_at": o.impact_at, "high_at": o.high_at, "peak": o.peak, "peak_at": o.peak_at, "reasons": o.reasons,
            "curve": [[p.at, p.score] for p in o.hours],
            "households": len(hh), "people": sum(len(u["members"]) for u in hh),
            "vulnerable_households": sum(u["vulnerable"] for u in hh),
            "sms_households": sum(any(c.last_via == "sms" or not c.smartphone for c in u["members"]) for u in hh),
            "earliest_leave_by": min(lbs) if lbs else None, "active_order": active.id if active else None})
    return {"now": now, "mode": "replay" if scenario.region() else "live", "zones": out_zones,
            "orders": [{"id": x.id, "zone_id": x.hazard_zone_id or 0, "zone": x.zone_name, "level": x.level, "status": x.status,
                        "issued_at": x.issued_at, "impact_at": x.impact_at, "households": x.households, "people": x.people,
                        "reasons": x.reasons, "progress": progress(db, x, now)} for x in orders]}
