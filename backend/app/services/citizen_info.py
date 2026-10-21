"""What the citizen app shows (docs/APP_PLAN.md): the Home screen outlook, the map's area layers,
family statuses, and the "S2E" emergency SMS queued when an emergency is declared.

All reads follow the replay clock (a Michaung replay shows Dec 2023 weather in Chennai) and stay
small (~1-5 KB) so a weak network can still load them; the ETag middleware turns repeats into 304s.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import severity as sv
from ..core import wire
from ..core.geo import LatLon, haversine_m, point_in_polygon
from . import clock, engine, live_feeds, scenario, scope
from .geom import to_latlon, to_ring

KT_PER_KMH = 1 / 1.852


def _km(a: LatLon, b: LatLon) -> float:
    return round(haversine_m(a, b) / 1000, 1)


def _ring_poly(geom, tol_m: float = 20.0) -> str:
    """A polygon as an encoded polyline (lat,lon precision 5), simplified: tiny on the wire."""
    ring = [[lon, lat] for lat, lon in to_ring(geom)]
    return wire.encode_polyline(wire.simplify(ring, tol_m))


# ---------- Home screen: weather now, area risk, rivers, cyclones, alerts ----------

def outlook(db: Session, lat: float, lon: float) -> dict:
    from ..routers import data as data_router            # replay weather / rivers / storm helpers
    now = clock.now()
    here = (lat, lon)
    replay = scenario.region() is not None

    # Weather now
    weather: Optional[dict] = None
    if replay:
        cells = list(data_router._weather_summary(db, now).values())
        cell = min(cells, key=lambda c: haversine_m(here, (c["lat"], c["lon"])), default=None)
        if cell is not None:
            last = cell["latest"] or {}
            weather = {"at": last.get("at"), "source": f"Replay: ECMWF IFS archive ({scenario.current()})",
                       "temp_c": None, "feels_c": None, "humidity_pct": last.get("humidity_pct"),
                       "wind_kt": _kt(last.get("wind_kmh")), "wind_dir_deg": None, "gust_kt": _kt(cell["gust_max_3h_kmh"]),
                       "pressure_hpa": last.get("pressure_hpa"), "rain_24h_mm": cell["rain_24h_mm"],
                       "rain_1h_max_3h_mm": cell["rain_1h_max_3h_mm"], "days": [],
                       "cell_km": _km(here, (cell["lat"], cell["lon"]))}
    else:
        weather = live_feeds.point_weather(lat, lon)
        if weather is None:                               # Open-Meteo unreachable: nearest live grid point
            pts = (live_feeds.overview().get("grid") or {}).get("points") or []
            p = min(pts, key=lambda q: haversine_m(here, (q["lat"], q["lon"])), default=None)
            if p is not None:
                weather = {**{k: p.get(k) for k in ("temp_c", "feels_c", "humidity_pct", "wind_kt", "wind_dir_deg",
                                                    "gust_kt", "pressure_hpa", "rain_24h_mm")},
                           "at": p.get("at"), "source": "Open-Meteo 3° grid (nearest point)",
                           "rain_1h_max_3h_mm": p.get("rain_mm_h"), "days": [], "cell_km": _km(here, (p["lat"], p["lon"]))}

    # Rivers near you + readings for the risk model
    rivers, readings = [], []
    if replay:
        for r, last in data_router._river_latest(db, now):
            rl = to_latlon(r.location)
            q = last.discharge_m3s if last else None
            if q is not None:
                readings.append(sv.RiverReading(r.name, rl, q, r.normal_m3s))
            ratio = round(q / r.normal_m3s, 1) if q is not None and r.normal_m3s else None
            rivers.append({"name": r.name, "river": r.name.split(" (")[0], "lat": rl[0], "lon": rl[1], "distance_km": _km(here, rl),
                           "discharge_cms": q, "ratio_to_normal": ratio, "severity": _ratio_level(ratio),
                           "forecast_severity": None, "trend": None})
    else:
        for g in live_feeds.overview().get("gauges") or []:
            gl = (g["lat"], g["lon"])
            if g.get("current_discharge_cms") is not None and g.get("normal_discharge_cms"):
                readings.append(sv.RiverReading(g["name"], gl, g["current_discharge_cms"], g["normal_discharge_cms"]))
            rivers.append({"name": g["name"], "river": g["river"], "state": g["state"], "lat": gl[0], "lon": gl[1],
                           "distance_km": _km(here, gl), "discharge_cms": g.get("current_discharge_cms"),
                           "ratio_to_normal": g.get("ratio_to_normal"), "severity": g.get("severity"),
                           "forecast_severity": g.get("forecast_severity"), "trend": g.get("trend"),
                           "forecast_7d": [round(x["discharge_cms"] or 0, 1) for x in g.get("forecast_7d", [])]})
    rivers.sort(key=lambda r: r["distance_km"])

    # Area risk (same explainable model as the dashboard's severity grid)
    risk = None
    if weather is not None:
        s = sv.assess(weather.get("rain_24h_mm") or 0, weather.get("rain_1h_max_3h_mm") or 0,
                      (weather.get("gust_kt") or 0) * 1.852, here, readings)
        risk = {"level": s.level, "score": s.score, "reasons": s.reasons[:3],
                "reason": s.reasons[0] if s.reasons else "No heavy rain, strong wind or high river near you."}

    # Cyclone watch (the replay storm; live cyclone feeds are P1)
    cyclones = []
    st = data_router.storm_track(None, db)
    if st.get("latest"):
        p = st["latest"]
        cyclones.append({"name": st["storm"], "at": p["at"], "lat": p["lat"], "lon": p["lon"], "wind_kt": p["wind_kt"],
                         "grade": p["grade"], "pressure_hpa": p["pressure_hpa"], "distance_km": _km(here, (p["lat"], p["lon"])),
                         "track": [[q["lon"], q["lat"]] for q in st["points"]][-40:]})

    return {"now": now, "mode": "replay" if replay else "live", "scenario": scenario.current(),
            "weather": weather, "risk": risk, "rivers": rivers[:3], "cyclones": cyclones,
            "alerts": alerts_at(db, here, rivers)}


def _kt(kmh) -> Optional[float]:
    return round(kmh * KT_PER_KMH, 1) if kmh is not None else None


def _ratio_level(ratio: Optional[float]) -> Optional[str]:
    if ratio is None:
        return None
    return "EXTREME_DANGER" if ratio >= 20 else "DANGER" if ratio >= 8 else "WARNING" if ratio >= 2 else "NORMAL"


def alerts_at(db: Session, here: LatLon, rivers: list[dict]) -> list[dict]:
    """Command-center alerts that matter at this place, most serious first."""
    out = []
    em = engine.active_emergency(db)
    if em is not None:
        inside = em.zone is None or point_in_polygon(here, to_ring(em.zone))
        out.append({"level": "EMERGENCY" if inside else "WARNING", "title": em.name,
                    "text": "Emergency declared for your area. Open the app for your shelter and route." if inside
                    else "An emergency is declared elsewhere in India. No action needed here.",
                    "kind": em.kind, "emergency_id": em.id, "in_zone": inside})
        for z in db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id)).all():
            if point_in_polygon(here, to_ring(z.area)):
                out.append({"level": "SEVERE" if z.severity >= 0.6 else "HIGH" if z.severity >= 0.4 else "MODERATE",
                            "title": f"You are inside a {z.kind} zone", "text": z.name or "Hazard zone", "kind": z.kind})
    for r in rivers:
        if r["distance_km"] <= 150 and (r.get("severity") in ("DANGER", "EXTREME_DANGER")
                                        or r.get("forecast_severity") in ("DANGER", "EXTREME_DANGER")):
            out.append({"level": "HIGH", "title": f"{r['river']} running high", "kind": "river",
                        "text": f"{r['name']}, {r['distance_km']:.0f} km away: {r.get('ratio_to_normal')}x normal."})
    return out


# ---------- map layers around a place ----------

def area(db: Session, lat: float, lon: float, r_km: float) -> dict:
    """Hazard zones, road blocks, shelters with free places, flooded sensors and verified reports
    within r_km. Geometry as encoded polylines (precision 5) to keep it small."""
    from ..routers import gateway as gw
    here = (lat, lon)
    d_lat = r_km / 111.0
    import math
    d_lon = r_km / (111.0 * max(0.2, math.cos(math.radians(lat))))
    env = func.ST_MakeEnvelope(lon - d_lon, lat - d_lat, lon + d_lon, lat + d_lat, 4326)
    em = engine.active_emergency(db)

    hazards = []
    if em is not None:
        for z in db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id,
                                                        func.ST_Intersects(m.HazardZone.area, env))).all():
            hazards.append({"id": z.id, "name": z.name, "kind": z.kind, "severity": round(z.severity, 2),
                            "blocks": z.blocks_routes, "p": _ring_poly(z.area)})

    roads = []
    for r in db.scalars(select(m.RoadBlock).where(m.RoadBlock.status != "cleared",
                                                   func.ST_Intersects(m.RoadBlock.area, env))).all():
        if r.line is not None:
            from .geom import to_shape
            geom = {"line": wire.encode_polyline([[x, y] for x, y in to_shape(r.line).coords])}
        else:
            geom = {"p": _ring_poly(r.area, 5)}
        roads.append({"id": r.id, "status": r.status, "cause": r.cause, "name": r.road_name, "source": r.source, **geom})

    occupancy: dict[int, int] = {}
    if em is not None:
        for sid in engine.checked_in(db, em).values():
            occupancy[sid] = occupancy.get(sid, 0) + 1
    shelters = []
    # Emergency: only shelters open for it (its area). No emergency: the official fixed shelters near
    # you (standby), so people know where they would go before anything happens.
    # A phone OUTSIDE the emergency's area (Chennai during a Bangalore emergency) is in normal mode
    # for this purpose: it gets its own area's official shelters, not an empty list.
    area_shape = scope.zone_shape(em)
    from shapely.geometry import Point
    inside_area = area_shape is not None and area_shape.contains(Point(here[1], here[0]))
    if em is not None and (inside_area or area_shape is None):
        cond = (m.Shelter.status == "open", scope.within(m.Shelter.location, em))
    else:
        cond = (m.Shelter.kind == "official", m.Shelter.status.in_(("open", "standby")))
    for s in db.scalars(select(m.Shelter).where(*cond, func.ST_Intersects(m.Shelter.location, env))).all():
        sl = to_latlon(s.location)
        used = occupancy.get(s.id, 0)
        shelters.append({"id": s.id, "name": s.name, "la": round(sl[0], 5), "lo": round(sl[1], 5), "cap": s.capacity,
                         "free": max(0, s.capacity - used), "ph": s.contact_phone, "km": _km(here, sl),
                         "k": s.kind, "st": s.status})
    shelters.sort(key=lambda x: x["km"])

    sensors = [{"id": n["id"], "name": n["name"], "la": n["lat"], "lo": n["lon"], "cm": n["water_cm"],
                "over": n["road_status"] != "clear"}
               for n in gw.list_nodes(db) if haversine_m(here, (n["lat"], n["lon"])) <= r_km * 1000]

    reports = []
    for x in db.scalars(select(m.CitizenReport).where(m.CitizenReport.status.in_(("verified", "blocked")),
                                                       m.CitizenReport.at <= clock.now(),
                                                       func.ST_Intersects(m.CitizenReport.location, env))).all():
        xl = to_latlon(x.location)
        reports.append({"id": x.id, "kind": x.kind, "la": round(xl[0], 5), "lo": round(xl[1], 5), "at": x.at})

    return {"emergency": {"id": em.id, "name": em.name, "kind": em.kind,
                          "zone": _ring_poly(em.zone, 50) if em.zone is not None else None} if em else None,
            "hazards": hazards, "roads": roads, "shelters": shelters[:60], "sensors": sensors, "reports": reports}


# ---------- family ----------

def family_statuses(db: Session, c: m.Citizen, em: Optional[m.Emergency]) -> list[dict]:
    """Everyone in the caller's household, and during an emergency how each one is:
    help (SOS) | shelter (checked in) | safe | ok (reporting) | at_risk (detector) | unknown (not heard)."""
    members = [c] if c.group_id is None else db.scalars(
        select(m.Citizen).where(m.Citizen.group_id == c.group_id).order_by(m.Citizen.id)).all()
    statuses: dict[int, dict] = {}
    if em is not None:
        now = clock.now()
        inside = engine.checked_in(db, em)
        _, assess = engine.assessments_now(db, em)
        last_ping = dict(db.execute(select(m.Ping.citizen_id, func.max(m.Ping.sent_at)).where(
            m.Ping.emergency_id == em.id, m.Ping.sent_at <= now,
            m.Ping.citizen_id.in_([x.id for x in members])).group_by(m.Ping.citizen_id)).all())
        for x in members:
            sos = engine._active_flag(x.sos_at, x.marked_safe_at, em, now)
            safe = engine._active_flag(x.marked_safe_at, x.sos_at, em, now)
            a = assess.get(str(x.id))
            if sos:
                s = "help"
            elif x.id in inside:
                s = "shelter"
            elif safe:
                s = "safe"
            elif a is not None and a.status == "RESCUE":
                s = "at_risk"
            elif x.id in last_ping:
                s = "ok"
            else:
                s = "unknown"
            sh = db.get(m.Shelter, inside[x.id]) if x.id in inside else None
            statuses[x.id] = {"s": s, "seen": last_ping.get(x.id), "shelter": sh.name if sh else None}
    return [{"id": x.id, "name": x.name, "relation": x.relation, "age": x.age, "me": x.id == c.id,
             "smartphone": x.smartphone, "phone": _mask(x.phone) if x.id != c.id else x.phone,
             **statuses.get(x.id, {})} for x in members]


def _mask(phone: str) -> str:
    return phone[:2] + "xxxxxx" + phone[-2:] if len(phone) >= 6 else phone


# ---------- "S2E": emergency alert by SMS ----------

def queue_emergency_sms(db: Session, em: m.Emergency) -> int:
    """On declare: queue an alert SMS (gateway outbox) to people who registered in the app and agreed
    to the privacy promise (consent_at), and whose home is inside the zone or not given. Smartphones
    get "S2E ..." (the app switches to emergency mode with no data); keypad phones get plain text.
    Simulated demo citizens (citizens.sim) are never texted."""
    ring = to_ring(em.zone) if em.zone is not None else None
    n = 0
    for c in db.scalars(select(m.Citizen).where(m.Citizen.consent_at.is_not(None), m.Citizen.sim.is_not(True))).all():
        if ring is not None and c.home_lat is not None and c.home_lon is not None \
                and not point_in_polygon((c.home_lat, c.home_lon), ring):
            continue
        body = wire.emergency_sms(em.id, em.kind, em.name) if c.smartphone else \
            (f"EMERGENCY: {em.name}. Reply SHELTER <pincode> for your shelter, HELP <message> if in danger, "
             f"SAFE when safe. Call 112.")[:320]
        db.add(m.SmsOutbox(at=clock.now(), phone=c.phone, body=body, citizen_id=c.id))
        n += 1
    return n


def queue_end_sms(db: Session, em: m.Emergency) -> int:
    """The emergency is over (ended, or switched off by a scenario change): a phone that only hears SMS
    would otherwise stay in emergency mode. Texted to everyone who got its alert by SMS or reported by SMS."""
    alert, plain = wire.emergency_sms(em.id, em.kind, em.name), f"EMERGENCY: {em.name}."
    ids = set(db.scalars(select(m.SmsOutbox.citizen_id).where(
        m.SmsOutbox.status == "sent", m.SmsOutbox.citizen_id.is_not(None),
        (m.SmsOutbox.body == alert) | m.SmsOutbox.body.startswith(plain, autoescape=True)).distinct()).all())
    ids |= set(db.scalars(select(m.Ping.citizen_id).where(m.Ping.emergency_id == em.id, m.Ping.source == "sms").distinct()).all())
    n = 0
    for c in db.scalars(select(m.Citizen).where(m.Citizen.id.in_(ids or {-1}), m.Citizen.sim.is_not(True))).all():
        body = wire.end_sms(em.id) if c.smartphone else f"EMERGENCY OVER: {em.name}. Follow official advice. Call 112 if in danger."[:320]
        db.add(m.SmsOutbox(at=clock.now(), phone=c.phone, body=body, citizen_id=c.id))
        n += 1
    return n

