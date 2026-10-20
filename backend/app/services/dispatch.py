"""DB glue for core/dispatch.py: which team for which task, and the waiting-time clocks."""
from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import dispatch as dp
from ..core import rescue as rr
from ..core.geo import haversine_m
from . import clock, engine, rescue, routing
from .geom import to_latlon, to_shape

FLOOD_KINDS = ("flood", "surge")
FLOOD_SEVERITY = 0.4                 # a HIGH or SEVERE flood / surge zone: vehicles cannot get in
TEAM_ACTIONS = ("accept", "en_route", "on_scene", "rescued", "not_found", "cant_reach", "dismiss")


def team_inputs(db: Session) -> list[dp.TeamIn]:
    now = clock.now()
    held: dict[int, list[str]] = {}
    for tid, st in db.execute(select(m.RescueTask.team_id, m.RescueTask.status).where(
            m.RescueTask.team_id.is_not(None), m.RescueTask.status.in_(rr.WITH_TEAM))).all():
        held.setdefault(tid, []).append(st)
    out = []
    for team in db.scalars(select(m.Team).order_by(m.Team.id)).all():
        # a fix stamped after the replay clock comes from another timeline (an old app, the real date): use the base
        mem = db.scalars(select(m.TeamMember).where(m.TeamMember.team_id == team.id, m.TeamMember.revoked.is_(False),
                                                    m.TeamMember.last_fix_at.is_not(None),
                                                    m.TeamMember.last_fix_at <= now + timedelta(minutes=5))
                         .order_by(m.TeamMember.last_fix_at.desc())).first()
        lat = lon = age = None
        if mem is not None:
            lat, lon, age = mem.last_lat, mem.last_lon, max(0.0, (now - mem.last_fix_at).total_seconds())
        elif team.base_lat is not None:
            lat, lon, age = team.base_lat, team.base_lon, 0.0
        out.append(dp.TeamIn(team.id, team.name, team.kind, team.capacity or 1, team.status, lat, lon, age, held.get(team.id, [])))
    return out


def _flood_rings(db: Session, em: m.Emergency) -> list:
    rows = db.scalars(select(m.HazardZone).where(m.HazardZone.emergency_id == em.id,
                                                 m.HazardZone.kind.in_(FLOOD_KINDS),
                                                 m.HazardZone.severity >= FLOOD_SEVERITY)).all()
    return [to_shape(z.area) for z in rows]


def task_input(db: Session, t: m.RescueTask, rings: Optional[list] = None) -> dp.TaskIn:
    from shapely.geometry import Point
    lat, lon = rescue.task_target(db, t)
    if rings is None:
        rings = _flood_rings(db, db.get(m.Emergency, t.emergency_id))
    flooded = any(r.contains(Point(lon, lat)) for r in rings)
    if t.kind == "zone" and t.hazard_zone_id:
        z = db.get(m.HazardZone, t.hazard_zone_id)
        flooded = flooded or (z is not None and z.kind in FLOOD_KINDS)
    people = rescue._people(db, t)
    text = " ".join(t.reasons or []).lower() + " " + " ".join((c.sos_note or "").lower() for c in people)
    medical = ("medical" in text or t.reply_reason == "medical" or any((c.pregnant or 0) > 0 for c in people))
    return dp.TaskIn(t.id, lat, lon, max(1, len(t.citizen_ids or [])),
                     (t.priority or 0) + (t.priority_boost or 0), flooded, medical)


def travel_fn(db: Session):
    """Road time for vehicle / foot teams (GraphHopper, around blocked roads), straight line for boats."""
    blocked = engine.blocked_areas(db)
    cache: dict = {}

    def travel(team: dp.TeamIn, task: dp.TaskIn):
        key = (team.kind, round(team.lat, 5), round(team.lon, 5), task.id)
        if key in cache:
            return cache[key]
        dist = haversine_m((team.lat, team.lon), (task.lat, task.lon))
        if team.kind == "boat" or dist < 150:
            r = (dist, dp.straight_travel(team, task, dist))
        else:
            res = routing.route((team.lat, team.lon), (task.lat, task.lon), blocked,
                                profile="foot" if team.kind == "foot" else "car", detail=False)
            # the person may be inside a blocked / flooded spot: roads end at its edge, the last bit is straight
            r = (res["distance_m"], res["time_s"]) if res else (dist, dp.straight_travel(team, task, dist))
        cache[key] = r
        return r
    return travel


def suggest(db: Session, t: m.RescueTask, limit: int = 5) -> dict:
    task = task_input(db, t)
    ranked = dp.rank(task, team_inputs(db), travel_fn(db))
    return {"task_id": t.id, "flooded": task.flooded, "medical": task.medical, "people": task.people,
            "teams": [s.as_dict() for s in ranked[:limit]]}


def plan(db: Session, em: m.Emergency) -> dict:
    """A plan for every task still waiting for a team."""
    rings = _flood_rings(db, em)
    rows = db.scalars(select(m.RescueTask).where(m.RescueTask.emergency_id == em.id,
                                                 m.RescueTask.status == rr.OPEN)).all()
    tasks = [task_input(db, t, rings) for t in rows]
    labels = {t.id: t for t in rows}
    planned = dp.plan(tasks, team_inputs(db), travel_fn(db))
    done = {task.id for task, _ in planned}
    return {"rows": [{"task_id": task.id, "priority": round(task.priority), "people": task.people, "flooded": task.flooded,
                      "medical": task.medical, "kind": labels[task.id].kind, **s.as_dict()} for task, s in planned],
            "no_team": [task.id for task in tasks if task.id not in done]}


# ---------- clocks: how long people have been waiting ----------

def clocks(db: Session, task_ids: list[int]) -> dict[int, dict]:
    """Per task: when it was assigned last and when a team last reported progress."""
    out: dict[int, dict] = {i: {} for i in task_ids}
    if not task_ids:
        return out
    for tid, kind, at in db.execute(select(m.TaskEvent.task_id, m.TaskEvent.kind, func.max(m.TaskEvent.at))
                                    .where(m.TaskEvent.task_id.in_(task_ids))
                                    .group_by(m.TaskEvent.task_id, m.TaskEvent.kind)).all():
        d = out[tid]
        if kind == "assign":
            d["assigned_at"] = at
        if kind in TEAM_ACTIONS:
            d["progress_at"] = max(at, d.get("progress_at", at))
    return out


def age_boost(waiting_min: float) -> float:
    """Waiting raises a task slowly (+1 per 2 min, at most +40), so nobody is forgotten at the bottom."""
    return min(40.0, max(0.0, waiting_min) / 2)


def stats(db: Session, em: m.Emergency) -> dict:
    now = clock.now()
    rows = db.scalars(select(m.RescueTask).where(m.RescueTask.emergency_id == em.id)).all()
    assigned = clocks(db, [t.id for t in rows])
    open_ = [t for t in rows if t.status == rr.OPEN]
    to_team = [(assigned[t.id]["assigned_at"] - t.created_at).total_seconds() / 60
               for t in rows if assigned[t.id].get("assigned_at") and t.created_at]
    to_close = [(t.closed_at - t.created_at).total_seconds() / 60 for t in rows
                if t.status == rr.CLOSED and t.closed_at and t.created_at]

    def med(xs):
        xs = [x for x in xs if x >= 0]
        return round(median(xs)) if xs else None
    return {"open": len(open_), "active": sum(t.status in rr.ACTIVE for t in rows),
            "oldest_wait_min": round(max(((now - t.created_at).total_seconds() / 60 for t in open_), default=0)) if open_ else None,
            "median_to_team_min": med(to_team), "median_to_rescue_min": med(to_close),
            "closed": sum(t.status == rr.CLOSED for t in rows), "dismissed": sum(t.status == rr.DISMISSED for t in rows),
            "cancelled": sum(t.status == rr.CANCELLED for t in rows)}
