"""Live All-India monitor (/api/live/*) and the past-disaster archive (/api/scenarios)."""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..config import settings
from ..core import demo_specs as ds
from ..core import scenarios as sc
from ..db import get_db
from ..services import clock, live, live_feeds, memo, scenario
from ..services.geom import point_wkt
from .common import OFFICIAL, detect_in_background, rebalance_in_background

router = APIRouter(prefix="/api", tags=["live & scenarios"])


# ---------- live All-India monitor ----------

@router.get("/live/overview")
def live_overview():
    """Live weather grid over India + 20 river gauges (GloFAS) with 7-day forecasts; cached, never fails."""
    return live_feeds.overview()


@router.get("/live/gauges/{gid}")
def live_gauge(gid: str):
    if gid.startswith("google:"):
        if not settings.google_flood_api_key:
            raise HTTPException(409, "GOOGLE_FLOOD_API_KEY is not configured")
        return {"id": gid, "forecast": live_feeds.google_forecast(gid.split(":", 1)[1])}
    g = next((x for x in live_feeds.overview()["gauges"] if x["id"] == gid), None)
    if g is None:
        raise HTTPException(404, "unknown gauge")
    return g


@router.get("/live/raw", dependencies=OFFICIAL)
def live_raw():
    """Raw cached feeds, written to app/data/live_snapshot.json by scripts/snapshot_live.py."""
    live_feeds.overview()
    return live_feeds.raw_for_snapshot()


# ---------- past disasters ----------

def _metrics(db: Session, s: sc.Scenario) -> dict:
    """Headline numbers computed from the loaded data (nothing typed in by hand)."""
    out: dict = {}
    if s.storm:
        out["peak_wind_kt"] = db.scalar(select(func.max(m.StormPoint.wind_kt)).where(m.StormPoint.storm == s.storm))
        out["track_points"] = db.scalar(select(func.count()).where(m.StormPoint.storm == s.storm))
    o, p = m.WeatherObs, m.WeatherPoint
    day = func.date_trunc("day", o.at)
    daily = (select(func.sum(o.precip_mm).label("mm")).join(p, p.id == o.point_id)
             .where(p.region == s.id).group_by(o.point_id, day).subquery())
    rain = db.scalar(select(func.max(daily.c.mm)))
    out["max_daily_rain_mm"] = round(rain) if rain is not None else None
    gust = db.scalar(select(func.max(o.gust_kmh)).join(p, p.id == o.point_id).where(p.region == s.id))
    out["max_gust_kt"] = round(gust / 1.852) if gust is not None else None
    r, ro = m.RiverPoint, m.RiverObs
    row = db.execute(select(r.name, func.max(ro.discharge_m3s) / r.normal_m3s).join(ro, ro.river_id == r.id)
                     .where(r.region == s.id).group_by(r.id).order_by((func.max(ro.discharge_m3s) / r.normal_m3s).desc())
                     .limit(1)).first()
    if row:
        out["peak_river"] = {"name": row[0], "times_normal": round(row[1], 1)}
    em = scenario.scenario_emergency(db, s.id) if s.id != "live" else None
    out["citizens"] = db.scalar(select(func.count(func.distinct(m.Ping.citizen_id))).where(m.Ping.emergency_id == em.id)) if em else 0
    w, so, e, n = s.bbox
    out["shelters"] = db.scalar(select(func.count()).select_from(m.Shelter).where(
        func.ST_Intersects(m.Shelter.location, func.ST_MakeEnvelope(w, so, e, n, 4326))))
    out["data_loaded"] = bool(out.get("track_points") or rain is not None or row)
    return out


def _scenario_dict(db: Session, s: sc.Scenario) -> dict:
    em = scenario.scenario_emergency(db, s.id) if s.id != "live" else None
    return {"id": s.id, "name": s.name, "short": s.short, "when": s.when, "badge": s.badge, "kind": s.kind,
            "bbox": s.bbox, "summary": s.summary, "tactical": s.tactical, "storm": s.storm,
            "default_at": s.default_at or None, "chapters": [list(c) for c in s.chapters],
            "deployable": bool(s.shelters), "emergency_id": em.id if em else None,
            "ready": True,                  # every past disaster opens as a live demo (services/demo.py)
            "gauges": list(s.gauges),
            # the demo's tactical area (west, south, east, north) and where the real phones pretend to be
            **({"focus": [ds.SPECS[s.id].bbox[1], ds.SPECS[s.id].bbox[0], ds.SPECS[s.id].bbox[3], ds.SPECS[s.id].bbox[2]],
                "victim_place": ds.SPECS[s.id].victim_label, "team_place": ds.SPECS[s.id].team_label}
               if s.id in ds.SPECS else {}),
            # ~70 ms of aggregate SQL per scenario: rebuilt only after a change or every 2 minutes.
            "metrics": memo.cached(f"metrics:{s.id}", 120, lambda: _metrics(db, s)) if s.id != "live" else {}}


@router.get("/scenarios")
def list_scenarios(db: Session = Depends(get_db)):
    # No live clock here (GET /api/ops/clock has it): the answer stays identical between polls (304).
    return {"current": scenario.current(), "scenarios": [_scenario_dict(db, s) for s in sc.SCENARIOS]}


class SelectIn(BaseModel):
    id: str


@router.post("/scenarios/select", dependencies=OFFICIAL)
def select_scenario(body: SelectIn, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """Switch between the live monitor and a past disaster. Nothing is deleted or re-simulated.

    Official-only: switching pauses the active emergency (pings are not stored while paused),
    so it must never be open to the public.
    """
    out = scenario.select_scenario(db, body.id)
    live.publish("scenario", out)
    live.publish("clock", clock.status())
    bg.add_task(detect_in_background)
    return out


@router.post("/scenarios/{sid}/deploy", dependencies=OFFICIAL)
def deploy(sid: str, bg: BackgroundTasks, db: Session = Depends(get_db)):
    """'Deploy tactical shelters here': adds the scenario's DEMO shelters and allocates.

    Simulated citizens exist only for Cyclone Michaung (scripts/simulate.py); here the
    tactical tools (shelters, roads, hazards, sensors, SMS) work on the archived event.
    """
    s = sc.BY_ID.get(sid)
    if s is None or not s.shelters:
        raise HTTPException(404, "this scenario has no shelter plan")
    if scenario.current() != sid:
        raise HTTPException(409, "switch to this scenario first")
    existing = set(db.scalars(select(m.Shelter.name)).all())
    made = 0
    for name, (lat, lon), pin, cap in s.shelters:
        if name in existing:
            continue
        db.add(m.Shelter(name=name, address=name.replace("DEMO ", ""), pincode=pin, location=point_wkt(lat, lon),
                         capacity=cap, supplies={}))
        made += 1
    db.commit()
    live.publish("shelter", {"deployed": made})
    bg.add_task(rebalance_in_background, f"{s.short}: shelters deployed")
    return {"created": made, "total": len(s.shelters)}

