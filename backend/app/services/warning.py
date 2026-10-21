"""The warning stage: before anything is declared, what does the forecast say, and which boundary
does the system recommend? (core/boundary.py for the shape, core/evacuation.py for the forecast.)"""
from __future__ import annotations

from datetime import timedelta
from typing import Optional

from shapely.geometry import Polygon
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import boundary as bd
from ..core import demo_specs as ds
from ..core import evacuation as ev
from ..core import scenarios as sc
from ..core.geo import haversine_m
from . import clock, demo, engine, evacuation, memo, scenario
from .geom import to_latlon

HORIZON_H = 36


def _ist(t) -> str:
    return (t + timedelta(hours=5, minutes=30)).strftime("%d %b %H:%M")


def _point_risks(db: Session, now) -> list[tuple[m.WeatherPoint, ev.Outlook, float]]:
    region = scenario.region()
    out = []
    for p in db.scalars(select(m.WeatherPoint).where(m.WeatherPoint.region == region)).all():
        lat, lon = to_latlon(p.location)
        hours = [ev.Hour(o.at, o.precip_mm or 0.0, o.gust_kmh or 0.0) for o in db.scalars(
            select(m.WeatherObs).where(m.WeatherObs.point_id == p.id, m.WeatherObs.at > now - timedelta(hours=24),
                                       m.WeatherObs.at <= now + timedelta(hours=HORIZON_H))).all()]
        proj = ev.project(hours, now, evacuation._replay_rivers(db, lat, lon, now), horizon_h=HORIZON_H)
        o = ev.decide(proj, now)
        rain = max((sum(h.rain_mm for h in hours if q.at - timedelta(hours=24) < h.at <= q.at) for q in proj), default=0.0)
        out.append((p, o, rain))
    return out


def recommend(db: Session) -> Optional[dict]:
    """A boundary for the coming danger (replay modes: the archive's next 36 h are the forecast)."""
    if scenario.region() is None:
        return None
    now = clock.now()

    def build():
        risks = _point_risks(db, now)
        pts = [bd.PointRisk(*to_latlon(p.location), o.peak, tuple(o.reasons)) for p, o, _ in risks]
        homes = [(c.home_lat, c.home_lon) for c in db.scalars(select(m.Citizen).where(m.Citizen.home_lat.is_not(None),
                                                                                    m.Citizen.consent_at.is_not(None))).all()]
        s = sc.BY_ID[scenario.current()]
        w, south, e, n = s.bbox
        homes = [h for h in homes if south <= h[0] <= n and w <= h[1] <= e]
        shelters = [to_latlon(x.location) for x in db.scalars(select(m.Shelter).where(m.Shelter.kind == "official")).all()]
        shelters = [h for h in shelters if south <= h[0] <= n and w <= h[1] <= e]
        spec = ds.SPECS.get(scenario.current())
        # a past disaster's documented danger areas (approximate) are its known hazard-prone places
        prone = [Polygon([(lo, la) for la, lo in demo._blob(z.center[0], z.center[1], z.rx_km, z.ry_km)]).buffer(0.018)
                 for z in spec.zones] if spec else []
        r = bd.recommend(pts, homes, shelters, (south, w, n, e), threshold=spec.warn_threshold if spec else bd.THRESHOLD,
                         prone=prone, merge=bool(spec and spec.merge_parts),
                         min_shelters=spec.min_shelters if spec and spec.scenario != "michaung_2023" else 0)
        if r is None:
            return None
        worst = max(risks, key=lambda x: x[1].peak)
        impact = min((o.impact_at or o.high_at for _, o, _ in risks if (o.impact_at or o.high_at)), default=None)
        return {"ring": [[la, lo] for la, lo in r.ring], "area_km2": r.area_km2, "people": r.people, "shelters": r.shelters,
                "peak": r.peak, "reasons": r.reasons, "max_rain_24h_mm": round(max(x[2] for x in risks)),
                "impact_at": impact, "worst_point": list(to_latlon(worst[0].location))}
    return memo.cached(("boundary", scenario.current(), now.replace(minute=0, second=0, microsecond=0)), 300, build)


def warning(db: Session) -> dict:
    """What the dashboard shows before an emergency is declared."""
    if engine.active_emergency(db) is not None or scenario.region() is None:
        return {"active": False}
    now = clock.now()
    rec = recommend(db)
    if rec is None:
        return {"active": False}
    s = sc.BY_ID[scenario.current()]
    lines = []
    storm = None
    if s.storm:
        p = db.scalars(select(m.StormPoint).where(m.StormPoint.storm == s.storm, m.StormPoint.at <= now)
                       .order_by(m.StormPoint.at.desc())).first()
        if p is not None:
            lat, lon = to_latlon(p.location)
            centre = rec["worst_point"]
            km = round(haversine_m((lat, lon), (centre[0], centre[1])) / 1000)
            grade = {"DD": "Deep depression", "D": "Depression", "CS": "Cyclonic storm", "SCS": "Severe cyclonic storm"}.get(p.grade, p.grade)
            storm = {"name": s.storm.split()[0].title(), "grade": grade, "wind_kt": p.wind_kt, "km": km, "at": p.at}
            lines.append(f"{grade} {storm['name']} {km} km away, winds {round(p.wind_kt or 0)} kt.")
    lines.append(f"Up to {rec['max_rain_24h_mm']} mm of rain in 24 h forecast" +
                 (f"; dangerous from {_ist(rec['impact_at'])} IST." if rec["impact_at"] else "."))
    lines += [r[0].upper() + r[1:] for r in rec["reasons"][:2] if "rain" not in r]
    spec = ds.SPECS.get(scenario.current())
    if spec and spec.terrain_note and spec.warn_threshold < bd.THRESHOLD:
        lines.append(f"Terrain: {spec.terrain_note}.")
    lines.append(f"{rec['people']} registered people and {rec['shelters']} official shelters inside the recommended boundary.")
    level = "RED" if rec["peak"] >= ev.SEVERE or (spec and spec.warn_threshold < bd.THRESHOLD) else "ORANGE"
    return {"active": True, "level": level, "title": f"{'Red' if level == 'RED' else 'Orange'} alert: {s.short}",
            "source": "Forecast from the replay archive (ECMWF IFS + GloFAS)" if scenario.region() else "Open-Meteo forecast",
            "lines": lines, "storm": storm, "recommendation": rec,
            "declare": {"name": spec.declare_name, "kind": spec.declare_kind} if spec else None}
