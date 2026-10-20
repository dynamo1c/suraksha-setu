"""Rescue teams and task threads (docs/RESCUE_CONTRACT.md).

/api/team/*   the rescue team app (X-Team-Token from a team code)
/api/teams    officials manage teams and their channels
/api/ops/rescue-tasks/{id}/...   officials: assign, act for a team on the radio, thread, timeline
"""
from __future__ import annotations

import asyncio
import secrets
import time
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..config import settings
from ..core import rescue as rr
from ..core import wire
from ..core.geo import haversine_m
from ..services import dispatch
from ..db import SessionLocal, get_db
from ..services import clock, engine, live, rescue, routing
from ..services.geom import to_ring
from .common import OFFICIAL

router = APIRouter(prefix="/api", tags=["rescue"])


def _digits(phone: Optional[str]) -> Optional[str]:
    d = "".join(ch for ch in (phone or "") if ch.isdigit())[-10:]
    return d if len(d) == 10 else None


def team_member(x_team_token: str = Header(...), db: Session = Depends(get_db)) -> m.TeamMember:
    mem = db.scalars(select(m.TeamMember).where(m.TeamMember.token == x_team_token)).first()
    if mem is None or mem.revoked:
        raise HTTPException(401, "unknown or revoked team token: sign in again with the team code")
    db.commit()                                          # give the connection back (long-poll: see current_citizen)
    return mem


# ---------- the rescue team app ----------

class LoginIn(BaseModel):
    code: str = Field(min_length=4, max_length=8)
    member_name: str = Field(min_length=1, max_length=60)
    phone: Optional[str] = None


@router.post("/team/login")
def team_login(body: LoginIn, db: Session = Depends(get_db)):
    team = db.scalars(select(m.Team).where(m.Team.code == body.code.strip().upper())).first()
    if team is None:
        raise HTTPException(401, "wrong team code")
    phone = _digits(body.phone)
    mem = m.TeamMember(team_id=team.id, name=body.member_name.strip(), phone=phone, token=secrets.token_urlsafe(32),
                       last_seen_at=clock.now(), last_via="data")
    db.add(mem)
    db.commit()
    live.publish("team", {"id": team.id, "member": mem.name})
    return {"token": mem.token, "member_id": mem.id,
            "team": {"id": team.id, "name": team.name, "kind": team.kind, "capacity": team.capacity},
            "sms_gateway": settings.sms_gateway_number or None, "server_time": clock.now().isoformat()}


@router.get("/team/sync")
async def team_sync(request: Request, mem: m.TeamMember = Depends(team_member),
                    wait: int = Query(0, ge=0, le=55), v: Optional[int] = None):
    """The team's state; long-poll like the citizen app (held until it differs from `v`)."""
    mid = mem.id

    def compute() -> dict:
        with SessionLocal() as s:
            me = s.get(m.TeamMember, mid)
            if me is None or me.revoked:
                raise HTTPException(401, "revoked")
            me.last_seen_at = clock.now()
            me.last_via = "data"
            state = rescue.team_state(s, me)
            s.commit()
            return state

    state = await run_in_threadpool(compute)
    if wait and v is not None and state["v"] == v:
        deadline, seen = time.monotonic() + wait, live.version()
        last = 0.0
        while time.monotonic() < deadline and not await request.is_disconnected():
            await asyncio.sleep(0.5)
            # something changed somewhere: recompute, but at most every 2 s per waiting phone (a burst
            # of changes = one recompute; every waiting phone recomputing on every change is the cost)
            if live.version() != seen and time.monotonic() - last >= 2.0:
                last = time.monotonic()
                seen = live.version()
                state = await run_in_threadpool(compute)
                if state["v"] != v:
                    break
    return state


@router.post("/team/up")
async def team_up(request: Request, mem: m.TeamMember = Depends(team_member), db: Session = Depends(get_db)):
    """One Wire v1 packet from a team phone: fixes + ACTION + MSG (raw bytes or base64url)."""
    raw = await request.body()
    if len(raw) > 4096:
        raise HTTPException(413, "packet too large")
    try:
        data = raw if request.headers.get("content-type", "").startswith("application/octet-stream") else wire.b64d(raw.decode("ascii"))
        u = wire.decode_uplink(data)
    except (wire.WireError, UnicodeDecodeError) as e:
        raise HTTPException(400, f"bad Wire v1 packet: {e}") from None
    return await run_in_threadpool(rescue.team_uplink, db, mem, u, "data")


@router.get("/team/route")
def team_route(task_id: int, profile: str = Query("car", pattern="^(car|foot|boat)$"),
               mem: m.TeamMember = Depends(team_member), db: Session = Depends(get_db)):
    """From the team's newest fix to the person, around every blocked road (a boat goes straight)."""
    t = db.get(m.RescueTask, task_id)
    if t is None or t.team_id != mem.team_id:
        raise HTTPException(404, "not your task")
    start = rescue.team_position(db, mem.team_id)
    if start is None:
        raise HTTPException(409, "no location from the team yet")
    goal = rescue.task_target(db, t)
    if profile == "boat":
        d = haversine_m(start, goal)
        return {"distance_m": round(d), "time_s": round(d / 2.5), "points": [list(start), list(goal)], "profile": "boat"}
    blocked = [to_ring(b.area) for b in engine.route_blocks(db)]
    r = routing.route(start, goal, blocked, profile)
    if r is None:
        raise HTTPException(409, "no safe road route: try on foot or by boat")
    return {"distance_m": round(r["distance_m"]), "time_s": round(r["time_s"]),
            "points": [[round(a, 5), round(b, 5)] for a, b in r["points"]], "profile": profile}


# ---------- teams (officials) ----------

class TeamIn(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    kind: str = Field(default="boat", pattern="^(boat|vehicle|foot|medical|supply)$")
    capacity: int = Field(default=8, ge=1, le=200)
    base_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    base_lon: Optional[float] = Field(default=None, ge=-180, le=180)


class TeamPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=40)
    kind: Optional[str] = Field(default=None, pattern="^(boat|vehicle|foot|medical|supply)$")
    capacity: Optional[int] = Field(default=None, ge=1, le=200)
    base_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    base_lon: Optional[float] = Field(default=None, ge=-180, le=180)
    status: Optional[str] = Field(default=None, pattern="^(available|busy|off_duty|backup|sos)$")


def _team_json(db: Session, team: m.Team) -> dict:
    members = db.scalars(select(m.TeamMember).where(m.TeamMember.team_id == team.id, m.TeamMember.revoked.is_(False))).all()
    pos = rescue.team_position(db, team.id)
    seen = max((x.last_seen_at for x in members if x.last_seen_at), default=None)
    active = db.scalars(select(m.RescueTask.id).where(m.RescueTask.team_id == team.id,
                                                      m.RescueTask.status.in_(rr.WITH_TEAM))).all()
    return {"id": team.id, "name": team.name, "kind": team.kind, "capacity": team.capacity, "code": team.code,
            "base": [team.base_lat, team.base_lon] if team.base_lat is not None else None,
            "status": team.status, "lat": pos[0] if pos else None, "lon": pos[1] if pos else None,
            "last_seen_at": seen, "members": [{"id": x.id, "name": x.name, "phone": x.phone, "via": x.last_via,
                                               "battery": x.battery, "last_seen_at": x.last_seen_at} for x in members],
            "tasks": list(active)}


@router.get("/teams", dependencies=OFFICIAL)
def list_teams(db: Session = Depends(get_db)):
    return [_team_json(db, t) for t in db.scalars(select(m.Team).order_by(m.Team.id)).all()]


@router.post("/teams", dependencies=OFFICIAL)
def create_team(body: TeamIn, db: Session = Depends(get_db)):
    team = rescue.new_team(db, body.name.strip(), body.kind, body.capacity)
    team.base_lat, team.base_lon = body.base_lat, body.base_lon
    db.commit()
    live.publish("team", {"id": team.id})
    return {"id": team.id, "code": team.code}


@router.patch("/teams/{team_id}", dependencies=OFFICIAL)
def update_team(team_id: int, body: TeamPatch, db: Session = Depends(get_db)):
    team = db.get(m.Team, team_id)
    if team is None:
        raise HTTPException(404)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(team, k, v)
    team.status_at = clock.now()
    db.commit()
    live.publish("team", {"id": team.id})
    return {"ok": True}


@router.post("/teams/{team_id}/code", dependencies=OFFICIAL)
def new_code(team_id: int, db: Session = Depends(get_db)):
    """A new code; every member signed in with the old one is signed out."""
    team = db.get(m.Team, team_id)
    if team is None:
        raise HTTPException(404)
    code = team.code = rescue.new_code(db)
    for mem in db.scalars(select(m.TeamMember).where(m.TeamMember.team_id == team.id)).all():
        mem.revoked = True
    db.commit()
    live.publish("team", {"id": team.id})
    return {"code": code}


@router.delete("/teams/{team_id}", dependencies=OFFICIAL)
def delete_team(team_id: int, db: Session = Depends(get_db)):
    team = db.get(m.Team, team_id)
    if team is None:
        return {"ok": True}
    if db.scalar(select(func.count()).select_from(m.RescueTask).where(m.RescueTask.team_id == team.id,
                                                                    m.RescueTask.status.in_(rr.WITH_TEAM))):
        raise HTTPException(409, "the team has active tasks: reassign them first")
    for t in db.scalars(select(m.RescueTask).where(m.RescueTask.team_id == team.id)).all():
        t.team_id = None                                # history keeps the name in `team`
    db.delete(team)
    db.commit()
    live.publish("team", {"id": team_id, "deleted": True})
    return {"ok": True}


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=400)


@router.get("/teams/{team_id}/messages", dependencies=OFFICIAL)
def team_channel(team_id: int, db: Session = Depends(get_db)):
    return [rescue._msg_json(x) for x in rescue.messages(db, team_id=team_id, limit=100)]


@router.post("/teams/{team_id}/messages", dependencies=OFFICIAL)
def team_channel_post(team_id: int, body: TextIn, db: Session = Depends(get_db)):
    if db.get(m.Team, team_id) is None:
        raise HTTPException(404)
    msg = rescue.post_message(db, "cc", None, "Command center", body.text.strip(), "data", team_id=team_id)
    db.commit()
    return {"id": msg.id}


# ---------- tasks (officials) ----------

class TaskAct(BaseModel):
    """Officials assign a team, or act for a team that reports by radio (the same rules apply)."""
    team_id: Optional[int] = None
    unassign: bool = False
    action: Optional[str] = Field(default=None, pattern="^(en_route|on_scene|rescued|not_found|dismiss|cant_reach)$")
    count: int = Field(default=0, ge=0, le=10000)
    place_id: Optional[int] = None
    reason: Optional[str] = Field(default=None, max_length=160)
    notes: Optional[str] = Field(default=None, max_length=1000)


@router.post("/ops/rescue-tasks/{tid}/act", dependencies=OFFICIAL)
def act_on_task(tid: int, body: TaskAct, db: Session = Depends(get_db)):
    t = db.get(m.RescueTask, tid)
    if t is None:
        raise HTTPException(404)
    err = None
    if body.notes is not None:
        t.notes = body.notes
    if body.unassign:
        err = rescue.assign(db, t, None)
    elif body.team_id is not None:
        team = db.get(m.Team, body.team_id)
        if team is None:
            raise HTTPException(404, "no such team")
        err = rescue.assign(db, t, team)
    elif body.action:
        data = {"by_official": True}
        if body.action == "rescued":
            t.rescued_count, t.dropoff_shelter_id = body.count, body.place_id
            data.update(count=body.count, dropoff=body.place_id)
        if body.action == "dismiss":
            t.dismiss_reason = (body.reason or "dismissed by an official")[:160]
            data.update(reason=t.dismiss_reason)
        if body.action == "cant_reach":
            data.update(reason=body.reason or "")
        err = rescue.apply(db, t, rr.team_action(rescue.view(t), body.action, clock.now()), "official", None, **data)
        if not err and body.action == "rescued" and body.place_id:
            rescue._drop_off(db, t, body.place_id)
    if err:
        db.commit()                                     # keep the "refused" event
        raise HTTPException(409, err)
    db.commit()
    return {"ok": True, "status": t.status}


@router.get("/ops/rescue-tasks/{tid}/messages", dependencies=OFFICIAL)
def task_thread(tid: int, db: Session = Depends(get_db)):
    return [rescue._msg_json(x) for x in rescue.messages(db, task_id=tid, limit=200)]


@router.post("/ops/rescue-tasks/{tid}/messages", dependencies=OFFICIAL)
def task_thread_post(tid: int, body: TextIn, db: Session = Depends(get_db)):
    t = db.get(m.RescueTask, tid)
    if t is None:
        raise HTTPException(404)
    msg = rescue.post_message(db, "cc", None, "Command center", body.text.strip(), "data", task=t)
    db.commit()
    return {"id": msg.id}


@router.get("/ops/rescue-tasks/{tid}/events", dependencies=OFFICIAL)
def task_events(tid: int, db: Session = Depends(get_db)):
    return [{"id": e.id, "at": e.at, "actor": e.actor, "actor_id": e.actor_id, "kind": e.kind, "data": e.data}
            for e in db.scalars(select(m.TaskEvent).where(m.TaskEvent.task_id == tid).order_by(m.TaskEvent.id)).all()]


# ---------- dispatch suggestions (core/dispatch.py) ----------

class PlanPair(BaseModel):
    task_id: int
    team_id: int


class PlanApply(BaseModel):
    pairs: list[PlanPair] = Field(min_length=1, max_length=200)


@router.get("/ops/rescue-tasks/{tid}/suggest", dependencies=OFFICIAL)
async def suggest_teams(tid: int):
    """The teams for one task, best first, each with its reasons ("1.2 km · ~9 min", "boat for a flooded area")."""
    def run():
        with SessionLocal() as db:
            t = db.get(m.RescueTask, tid)
            if t is None:
                raise HTTPException(404)
            return dispatch.suggest(db, t)
    return await run_in_threadpool(run)


@router.get("/ops/dispatch-plan", dependencies=OFFICIAL)
async def dispatch_plan():
    """A team for every task still waiting: highest priority first; nothing is assigned until accepted."""
    def run():
        with SessionLocal() as db:
            em = db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True))).first()
            return dispatch.plan(db, em) if em else {"rows": [], "no_team": []}
    return await run_in_threadpool(run)


@router.post("/ops/dispatch-plan/apply", dependencies=OFFICIAL)
def apply_plan(body: PlanApply, db: Session = Depends(get_db)):
    done, errors = [], []
    for p in body.pairs:
        t, team = db.get(m.RescueTask, p.task_id), db.get(m.Team, p.team_id)
        if t is None or team is None:
            errors.append({"task_id": p.task_id, "error": "not found"})
            continue
        if t.status != rr.OPEN:
            errors.append({"task_id": p.task_id, "error": f"already {t.status.replace('_', ' ')}"})
            continue
        err = rescue.assign(db, t, team)
        (errors.append({"task_id": p.task_id, "error": err}) if err else done.append(p.task_id))
    db.commit()
    return {"assigned": done, "errors": errors}


@router.get("/ops/rescue-stats", dependencies=OFFICIAL)
def rescue_stats(db: Session = Depends(get_db)):
    em = db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True))).first()
    return dispatch.stats(db, em) if em else {}


# ---------- one or two teams for a whole locality (many SOS at once) ----------

class GroupIn(BaseModel):
    task_ids: list[int] = Field(default_factory=list, max_length=200)
    circle: Optional[tuple[float, float, float]] = None      # (lat, lon, radius m): every waiting task inside
    team_ids: list[int] = Field(default_factory=list, max_length=2)


def _group_tasks(db: Session, body: GroupIn) -> list[m.RescueTask]:
    em = db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True))).first()
    if em is None:
        raise HTTPException(409, "no active emergency")
    q = select(m.RescueTask).where(m.RescueTask.emergency_id == em.id, m.RescueTask.status.in_(rr.ACTIVE))
    rows = db.scalars(q).all()
    if body.circle:
        la, lo, r = body.circle
        # an area selection takes the tasks still waiting for a team; ticked ids may also move a dispatched one
        rows = [t for t in rows if t.status == "open" and haversine_m(rescue.task_target(db, t), (la, lo)) <= r]
    if body.task_ids:
        rows = [t for t in rows if t.id in set(body.task_ids)] if not body.circle else rows
    return rows


@router.post("/ops/rescue-tasks/group-suggest", dependencies=OFFICIAL)
def group_suggest(body: GroupIn, db: Session = Depends(get_db)):
    """The tasks in the selection and the best teams for the whole group (seats for everyone)."""
    from ..core import dispatch as dp
    tasks = _group_tasks(db, body)
    if not tasks:
        return {"tasks": [], "people": 0, "teams": []}
    ins = [dispatch.task_input(db, t) for t in tasks]
    people = sum(x.people for x in ins)
    centre = dp.TaskIn(0, sum(x.lat for x in ins) / len(ins), sum(x.lon for x in ins) / len(ins), people,
                       max(x.priority for x in ins), any(x.flooded for x in ins), any(x.medical for x in ins))
    ranked = dp.rank(centre, dispatch.team_inputs(db), dispatch.travel_fn(db))
    return {"tasks": [{"id": t.id, "status": t.status, "people": len(t.citizen_ids or []), "lat": x.lat, "lon": x.lon}
                      for t, x in zip(tasks, ins)],
            "people": people, "flooded": centre.flooded, "medical": centre.medical,
            "teams": [s.as_dict() for s in ranked[:6]]}


@router.post("/ops/rescue-tasks/group-assign", dependencies=OFFICIAL)
def group_assign(body: GroupIn, db: Session = Depends(get_db)):
    """Give the selected tasks to one team, or split them between two (each task to the nearer team,
    halves kept even). Tasks already finished are skipped."""
    if not 1 <= len(body.team_ids) <= 2:
        raise HTTPException(422, "choose one or two teams")
    teams = [db.get(m.Team, i) for i in body.team_ids]
    if any(t is None for t in teams):
        raise HTTPException(404, "team not found")
    tasks = [t for t in _group_tasks(db, body) if t.status in rr.ACTIVE]
    if not tasks:
        raise HTTPException(409, "no waiting task in the selection")
    pos = {}
    for tm in teams:
        p = rescue.team_position(db, tm.id)
        pos[tm.id] = p or ((tm.base_lat, tm.base_lon) if tm.base_lat is not None else None)
    targets = {t.id: rescue.task_target(db, t) for t in tasks}
    plan: dict[int, int] = {}
    if len(teams) == 1:
        plan = {t.id: teams[0].id for t in tasks}
    else:
        a, b = teams
        cap = -(-len(tasks) // 2)
        # tasks most clearly closer to one team first, until that team has its half
        def gap(t):
            pa, pb = pos[a.id], pos[b.id]
            if pa is None or pb is None:
                return 0
            return haversine_m(targets[t.id], pa) - haversine_m(targets[t.id], pb)
        count = {a.id: 0, b.id: 0}
        for t in sorted(tasks, key=lambda t: -abs(gap(t))):
            want = a.id if gap(t) <= 0 else b.id
            other = b.id if want == a.id else a.id
            pick = want if count[want] < cap else other
            plan[t.id] = pick
            count[pick] += 1
    done, errors = [], []
    by_id = {t.id: t for t in tasks}
    for tid, team_id in plan.items():
        t = by_id[tid]
        if t.team_id == team_id:
            done.append({"task_id": tid, "team_id": team_id, "unchanged": True})
            continue
        err = rescue.assign(db, t, db.get(m.Team, team_id))
        (errors.append({"task_id": tid, "error": err}) if err else done.append({"task_id": tid, "team_id": team_id}))
    db.commit()
    return {"assigned": done, "errors": errors,
            "per_team": {tm.name: sum(1 for x in done if x["team_id"] == tm.id) for tm in teams}}
