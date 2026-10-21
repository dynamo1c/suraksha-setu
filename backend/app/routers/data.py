"""Official hazard data for the dashboard: cyclone track, weather, rivers, area severity.

Every read endpoint only returns data up to the replay clock's "now"
(services/clock.py), so a replayed cyclone unfolds on the dashboard as if live.
Data is loaded by scripts/load_michaung.py through POST /api/data/import.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import road_risk as rr
from ..core import scenarios as scn
from ..core import severity as sv
from ..core.geo import LatLon, centroid, haversine_m
from ..db import get_db
from ..services import clock, engine, scenario
from ..services.geom import point_wkt, to_latlon, to_ring
from .common import OFFICIAL

router = APIRouter(prefix="/api/data", tags=["hazard data"])

CHENNAI = (13.0827, 80.2707)      # Chennai Central, for "distance from the city"
KT_TO_KMH = 1.852


# ---------- import (used by scripts/load_michaung.py) ----------

class StormPointIn(BaseModel):
    at: datetime
    lat: float
    lon: float
    wind_kt: Optional[float] = None
    pressure_hpa: Optional[float] = None
    grade: str = ""
    agency: str = ""
    dist_to_land_km: Optional[float] = None


class StormIn(BaseModel):
    name: str
    points: list[StormPointIn]


class WeatherObsIn(BaseModel):
    at: datetime
    precip_mm: Optional[float] = None
    wind_kmh: Optional[float] = None
    gust_kmh: Optional[float] = None
    pressure_hpa: Optional[float] = None
    humidity_pct: Optional[float] = None


class WeatherPointIn(BaseModel):
    name: str
    region: str = "michaung_2023"           # scenario id (core/scenarios.py)
    lat: float
    lon: float
    obs: list[WeatherObsIn]


class RiverObsIn(BaseModel):
    at: datetime
    discharge_m3s: Optional[float] = None


class RiverIn(BaseModel):
    name: str
    region: str = "michaung_2023"
    lat: float
    lon: float
    normal_m3s: float = Field(gt=0)
    note: str = ""
    obs: list[RiverObsIn]


class ImportIn(BaseModel):
    storms: list[StormIn] = []
    weather: list[WeatherPointIn] = []
    rivers: list[RiverIn] = []


@router.post("/import", dependencies=OFFICIAL)
def import_data(body: ImportIn, db: Session = Depends(get_db)):
    """Replace-style import: re-running it with the same data never creates duplicates."""
    for s in body.storms:
        db.execute(delete(m.StormPoint).where(m.StormPoint.storm == s.name))
        if s.points:
            db.execute(insert(m.StormPoint), [
                {"storm": s.name, "at": p.at, "location": point_wkt(p.lat, p.lon), "wind_kt": p.wind_kt,
                 "pressure_hpa": p.pressure_hpa, "grade": p.grade, "agency": p.agency,
                 "dist_to_land_km": p.dist_to_land_km} for p in s.points])
    for w in body.weather:
        pt = db.scalars(select(m.WeatherPoint).where(m.WeatherPoint.name == w.name)).first() \
            or m.WeatherPoint(name=w.name)
        pt.location, pt.region = point_wkt(w.lat, w.lon), w.region
        db.add(pt)
        db.flush()
        db.execute(delete(m.WeatherObs).where(m.WeatherObs.point_id == pt.id))
        if w.obs:
            db.execute(insert(m.WeatherObs), [{"point_id": pt.id, **o.model_dump()} for o in w.obs])
    for r in body.rivers:
        rp = db.scalars(select(m.RiverPoint).where(m.RiverPoint.name == r.name)).first() or m.RiverPoint(name=r.name)
        rp.location, rp.normal_m3s, rp.note, rp.region = point_wkt(r.lat, r.lon), r.normal_m3s, r.note, r.region
        db.add(rp)
        db.flush()
        db.execute(delete(m.RiverObs).where(m.RiverObs.river_id == rp.id))
        if r.obs:
            db.execute(insert(m.RiverObs), [{"river_id": rp.id, **o.model_dump()} for o in r.obs])
    db.commit()
    return {"storms": len(body.storms), "weather_points": len(body.weather), "rivers": len(body.rivers),
            "weather_obs": sum(len(w.obs) for w in body.weather)}


# ---------- cyclone track ----------

def _storm_dict(p: m.StormPoint) -> dict:
    lat, lon = to_latlon(p.location)
    return {"at": p.at, "lat": lat, "lon": lon, "wind_kt": p.wind_kt,
            "wind_kmh": round(p.wind_kt * KT_TO_KMH) if p.wind_kt is not None else None,
            "pressure_hpa": p.pressure_hpa, "grade": p.grade, "agency": p.agency,
            "dist_to_land_km": p.dist_to_land_km,
            "dist_to_chennai_km": round(haversine_m((lat, lon), CHENNAI) / 1000)}


@router.get("/storms")
def list_storms(db: Session = Depends(get_db)):
    rows = db.execute(select(m.StormPoint.storm, func.min(m.StormPoint.at), func.max(m.StormPoint.at))
                      .group_by(m.StormPoint.storm)).all()
    return [{"storm": s, "first": a, "last": b} for s, a, b in rows]


@router.get("/storm")
def storm_track(storm: Optional[str] = None, db: Session = Depends(get_db)):
    """Track up to now. `storm` defaults to the current scenario's storm (none in live mode)."""
    now = clock.now()
    if storm is None:
        storm = scn.BY_ID[scenario.current()].storm
        if storm is None:
            return {"storm": None, "now": now, "points": [], "latest": None}
    pts = db.scalars(select(m.StormPoint).where(m.StormPoint.storm == storm, m.StormPoint.at <= now)
                     .order_by(m.StormPoint.at)).all()
    out = [_storm_dict(p) for p in pts]
    return {"storm": storm, "now": now, "points": out, "latest": out[-1] if out else None}


# ---------- weather ----------

def _weather_summary(db: Session, now: datetime) -> dict[int, dict]:
    """Per weather point of the current scenario: last-24 h rain, heaviest hour and strongest gust in
    the last 3 h, latest values. Empty in live mode (live weather is /api/live/overview)."""
    o = m.WeatherObs
    if scenario.region() is None:
        return {}
    rain24 = dict(db.execute(select(o.point_id, func.coalesce(func.sum(o.precip_mm), 0))
                             .where(o.at > now - timedelta(hours=24), o.at <= now).group_by(o.point_id)).all())
    recent = {pid: (r1, g) for pid, r1, g in db.execute(
        select(o.point_id, func.coalesce(func.max(o.precip_mm), 0), func.coalesce(func.max(o.gust_kmh), 0))
        .where(o.at > now - timedelta(hours=3), o.at <= now).group_by(o.point_id)).all()}
    latest = {row.point_id: row for row in db.scalars(
        select(o).distinct(o.point_id).where(o.at <= now).order_by(o.point_id, o.at.desc())).all()}
    out = {}
    for pt in db.scalars(select(m.WeatherPoint).where(m.WeatherPoint.region == scenario.region())
                         .order_by(m.WeatherPoint.id)).all():
        last = latest.get(pt.id)
        r1, g = recent.get(pt.id, (0.0, 0.0))
        lat, lon = to_latlon(pt.location)
        out[pt.id] = {
            "id": pt.id, "name": pt.name, "lat": lat, "lon": lon,
            "rain_24h_mm": round(rain24.get(pt.id, 0.0), 1), "rain_1h_max_3h_mm": round(r1, 1),
            "gust_max_3h_kmh": round(g, 1),
            "latest": None if last is None else {
                "at": last.at, "precip_mm": last.precip_mm, "wind_kmh": last.wind_kmh, "gust_kmh": last.gust_kmh,
                "pressure_hpa": last.pressure_hpa, "humidity_pct": last.humidity_pct},
        }
    return out


@router.get("/weather")
def weather_now(db: Session = Depends(get_db)):
    """Latest weather at every grid point (for map layers)."""
    now = clock.now()
    return {"now": now, "points": list(_weather_summary(db, now).values())}


@router.get("/weather/{point_id}")
def weather_series(point_id: int, hours: int = Query(72, ge=1, le=24 * 31), db: Session = Depends(get_db)):
    """Hourly series for one grid point, ending now (for charts)."""
    pt = db.get(m.WeatherPoint, point_id)
    if not pt:
        raise HTTPException(404)
    now = clock.now()
    rows = db.scalars(select(m.WeatherObs).where(m.WeatherObs.point_id == point_id,
                                                 m.WeatherObs.at > now - timedelta(hours=hours),
                                                 m.WeatherObs.at <= now).order_by(m.WeatherObs.at)).all()
    lat, lon = to_latlon(pt.location)
    return {"id": pt.id, "name": pt.name, "lat": lat, "lon": lon, "now": now,
            "series": [{"at": r.at, "precip_mm": r.precip_mm, "wind_kmh": r.wind_kmh, "gust_kmh": r.gust_kmh,
                        "pressure_hpa": r.pressure_hpa, "humidity_pct": r.humidity_pct} for r in rows]}


# ---------- rivers ----------

def _river_latest(db: Session, now: datetime) -> list[tuple[m.RiverPoint, Optional[m.RiverObs]]]:
    o = m.RiverObs
    if scenario.region() is None:
        return []
    latest = {row.river_id: row for row in db.scalars(
        select(o).distinct(o.river_id).where(o.at <= now).order_by(o.river_id, o.at.desc())).all()}
    return [(r, latest.get(r.id)) for r in db.scalars(select(m.RiverPoint).where(m.RiverPoint.region == scenario.region())
                                                      .order_by(m.RiverPoint.id)).all()]


@router.get("/rivers")
def rivers(days: int = Query(10, ge=1, le=120), db: Session = Depends(get_db)):
    """Daily river discharge up to today, with how many times normal it is."""
    now = clock.now()
    out = []
    for r, last in _river_latest(db, now):
        rows = db.scalars(select(m.RiverObs).where(m.RiverObs.river_id == r.id,
                                                   m.RiverObs.at > now - timedelta(days=days),
                                                   m.RiverObs.at <= now).order_by(m.RiverObs.at)).all()
        lat, lon = to_latlon(r.location)
        q = last.discharge_m3s if last else None
        out.append({"id": r.id, "name": r.name, "lat": lat, "lon": lon, "normal_m3s": r.normal_m3s, "note": r.note,
                    "discharge_m3s": q, "times_normal": round(q / r.normal_m3s, 1) if q is not None else None,
                    "series": [{"at": x.at, "discharge_m3s": x.discharge_m3s} for x in rows]})
    return {"now": now, "rivers": out}


# ---------- severity ----------

def _nearest(at: LatLon, cells: list[dict]) -> Optional[dict]:
    return min(cells, key=lambda c: haversine_m(at, (c["lat"], c["lon"])), default=None)


def river_readings(db: Session, now: datetime) -> list[sv.RiverReading]:
    return [sv.RiverReading(r.name, to_latlon(r.location), last.discharge_m3s, r.normal_m3s)
            for r, last in _river_latest(db, now) if last is not None and last.discharge_m3s is not None]


def _rate(at: LatLon, c: dict, readings: list[sv.RiverReading]) -> dict:
    s = sv.assess(c["rain_24h_mm"], c["rain_1h_max_3h_mm"], c["gust_max_3h_kmh"], at, readings)
    return {"score": s.score, "level": s.level, "components": s.components, "reasons": s.reasons}


def zone_severities(db: Session, em: Optional[m.Emergency], now: datetime,
                    cells: Optional[list[dict]] = None, readings: Optional[list[sv.RiverReading]] = None) -> list[dict]:
    """Live (suggested) severity for every hazard zone of the emergency, from the nearest weather cell."""
    cells = list(_weather_summary(db, now).values()) if cells is None else cells
    readings = river_readings(db, now) if readings is None else readings
    out = []
    if em and cells:
        for z in db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id)
                            .order_by(m.HazardZone.id)).all():
            ring = to_ring(z.area)
            at = centroid(ring[:-1] if len(ring) > 1 and ring[0] == ring[-1] else ring)
            out.append({"hazard_zone_id": z.id, "name": z.name, "kind": z.kind, "official_severity": z.severity,
                        "lat": at[0], "lon": at[1], **_rate(at, _nearest(at, cells), readings)})
    return out


@router.get("/severity")
def severity(db: Session = Depends(get_db)):
    """Explainable 0..1 severity per weather grid cell and per hazard zone of the active emergency."""
    now = clock.now()
    cells = list(_weather_summary(db, now).values())
    readings = river_readings(db, now)
    cell_out = [{"point_id": c["id"], "name": c["name"], "lat": c["lat"], "lon": c["lon"],
                 **_rate((c["lat"], c["lon"]), c, readings)} for c in cells]
    zone_out = zone_severities(db, engine.active_emergency(db), now, cells, readings)
    worst = max(cell_out, key=lambda c: c["score"], default=None)
    grid = scn.BY_ID[scenario.current()].grid
    return {"now": now, "weights": sv.WEIGHTS, "worst": worst, "cells": cell_out, "zones": zone_out,
            "cell_deg": grid["step"] if grid else 0.1}


# ---------- road flood risk ----------

RISK_MAX_CELL_M = 40_000       # the Assam grid is 0.5° (Dibrugarh sits ~30 km from its nearest cell)


def road_risks(db: Session, now: datetime) -> list[tuple[rr.Corridor, rr.RoadRisk, Optional[dict]]]:
    """(corridor, risk, nearest weather cell) for every key road, at replay-clock `now`."""
    cells = list(_weather_summary(db, now).values())
    readings = river_readings(db, now)
    from shapely.geometry import LineString
    from ..services import engine as _engine, scope as _scope
    area = _scope.zone_shape(_engine.active_emergency(db))
    out = []
    for c in rr.CORRIDORS:
        # An active emergency elsewhere (Bangalore) has nothing to do with these Chennai roads.
        if area is not None and not area.intersects(LineString([(lon, lat) for lat, lon in c.points])):
            continue
        cell = _nearest(c.middle, cells)
        if cell is None:                       # no weather grid (live mode): susceptibility only, rated LOW
            out.append((c, rr.assess(c, 0.0, 0.0, readings), None))
            continue
        # Roads of another disaster (Chennai roads in the Kerala replay): no weather near them.
        if haversine_m(c.middle, (cell["lat"], cell["lon"])) > RISK_MAX_CELL_M:
            continue
        out.append((c, rr.assess(c, cell["rain_24h_mm"], cell["rain_1h_max_3h_mm"], readings), cell))
    return out
