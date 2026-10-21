"""Rescue tasks, teams and message threads on the database (the rules are core/rescue.py).

Every change goes through apply(): the state moves (or is refused with a reason), an event row is
written, the people concerned are told on the channel they can receive (data state + long-poll
always; an SMS through the gateway for phones last heard by SMS, plain text for keypad phones),
and the dashboard gets a live event. docs/RESCUE_CONTRACT.md is the contract.
"""
from __future__ import annotations

import json
import secrets
import zlib
from datetime import datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from .. import models as m
from ..core import rescue as rr
from ..core import wire
from ..core.geo import haversine_m
from . import clock, live
from .geom import point_wkt, to_latlon

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"      # no 0/O, 1/I: read out over a radio
SHOW_CLOSED_FOR = timedelta(hours=1)                    # a phone keeps showing a finished rescue this long
TEAM_N_ACTIVE, TEAM_N_IDLE = 30, 300                    # team location interval (s)
STATUS_TEXT = {
    "open": "Help request received. A rescue team will be assigned.",
    "assigned": "A rescue team is assigned to you",
    "en_route": "The rescue team is on the way",
    "on_scene": "The rescue team is at your location",
    "searching": "The rescue team is at your location and cannot find you",
    "awaiting_confirm": "The rescue team says you have been rescued",
    "closed": "Rescue complete",
    "dismissed": "The rescue team could not find anyone and closed the request",
    "cancelled": "Help request cancelled",
}
REASON_TEXT = {"cant_see_team": "cannot see any team", "wrong_place": "the team went to the wrong place",
               "stuck_water": "stuck in deep water", "stuck_roof": "stuck on a roof", "trapped_inside": "trapped inside",
               "others_need_help": "others here still need help", "medical": "medical emergency", "other": "other"}


# ---------- reading ----------

def view(t: m.RescueTask) -> rr.TaskView:
    return rr.TaskView(t.status, t.kind or "cluster", t.team_id, t.question, t.question_at, t.question_deadline, t.reply_at)


def tasks_with(db: Session, cid: int):
    """Rescue tasks that include this citizen, newest first."""
    return db.scalars(select(m.RescueTask).where(cast(m.RescueTask.citizen_ids, JSONB).contains([cid]))
                      .order_by(m.RescueTask.updated_at.desc(), m.RescueTask.id.desc())).all()


def citizen_task(db: Session, c: m.Citizen, em: Optional[m.Emergency], include_recent: bool = True) -> Optional[m.RescueTask]:
    """The citizen's current rescue: an active one, else (for display) one finished within the hour."""
    if em is None:
        return None
    now = clock.now()
    recent = None
    sweep = None
    for t in tasks_with(db, c.id):
        if t.emergency_id != em.id:
            continue
        if t.status in rr.ACTIVE:
            # the person's own rescue (SOS, stranded) comes before an area sweep they are only counted in
            if t.kind == "zone":
                sweep = sweep or t
                continue
            return t
        if include_recent and recent is None and t.closed_at and now - t.closed_at <= SHOW_CLOSED_FOR:
            recent = t
    return sweep or recent


def team_task_people(db: Session, team_id: int) -> set[int]:
    """Citizens in the team's active tasks (their phones show the team's distance)."""
    out: set[int] = set()
    for ids in db.scalars(select(m.RescueTask.citizen_ids).where(m.RescueTask.team_id == team_id,
                                                                m.RescueTask.status.in_(rr.WITH_TEAM))).all():
        out.update(ids or [])
    return out


def team_of(db: Session, t: m.RescueTask) -> Optional[m.Team]:
    return db.get(m.Team, t.team_id) if t.team_id else None


def team_position(db: Session, team_id: int) -> Optional[tuple[float, float]]:
    mem = db.scalars(select(m.TeamMember).where(m.TeamMember.team_id == team_id, m.TeamMember.last_fix_at.is_not(None),
                                                m.TeamMember.last_fix_at <= clock.now() + timedelta(minutes=5),
                                                m.TeamMember.revoked.is_(False))
                     .order_by(m.TeamMember.last_fix_at.desc())).first()
    return (mem.last_lat, mem.last_lon) if mem else None


def person_position(db: Session, cid: int) -> Optional[tuple[float, float, datetime]]:
    row = db.execute(select(func.ST_Y(m.Ping.location), func.ST_X(m.Ping.location), m.Ping.sent_at)
                     .where(m.Ping.citizen_id == cid, m.Ping.sent_at <= clock.now())
                     .order_by(m.Ping.sent_at.desc()).limit(1)).first()
    return (row[0], row[1], row[2]) if row else None


def task_target(db: Session, t: m.RescueTask) -> tuple[float, float]:
    """Where the team should go: the newest fix of anyone in the task, else the task's point."""
    best = None
    for cid in t.citizen_ids or []:
        p = person_position(db, cid)
        if p and (best is None or p[2] > best[2]):
            best = p
    return (best[0], best[1]) if best else to_latlon(t.location)


def team_distance(db: Session, t: m.RescueTask) -> Optional[float]:
    if not t.team_id:
        return None
    tp = team_position(db, t.team_id)
    return haversine_m(tp, task_target(db, t)) if tp else None


def messages(db: Session, task_id: Optional[int] = None, team_id: Optional[int] = None, limit: int = 20) -> list[m.Message]:
    q = select(m.Message)
    q = q.where(m.Message.task_id == task_id) if task_id else q.where(m.Message.team_id == team_id, m.Message.task_id.is_(None))
    return list(reversed(db.scalars(q.order_by(m.Message.id.desc()).limit(limit)).all()))


# ---------- writing ----------

def event(db: Session, t: m.RescueTask, actor: str, actor_id: Optional[int], kind: str, **data) -> None:
    db.add(m.TaskEvent(task_id=t.id, at=clock.now(), actor=actor, actor_id=actor_id, kind=kind,
                       data={k: v for k, v in data.items() if v not in (None, "")}))


def apply(db: Session, t: m.RescueTask, o: rr.Outcome, actor: str, actor_id: Optional[int], **data) -> Optional[str]:
    """Apply a rule outcome. Returns the refusal text, or None when it was applied."""
    if not o.ok:
        event(db, t, actor, actor_id, f"refused:{o.event}"[:20], error=o.error)
        return o.error
    now = clock.now()
    old_team = t.team_id
    t.status = o.status
    if not o.keep_question:
        t.question = o.question
        t.question_at = now if o.question else None
        t.question_deadline = o.question_deadline
    if o.clear_team:
        t.team_id = None
    t.priority_boost = (t.priority_boost or 0) + o.boost
    if o.status in rr.FINAL:
        t.closed_at = now
    elif t.closed_at is not None:
        t.closed_at = None
    t.updated_at = now
    people = db.scalars(select(m.Citizen).where(m.Citizen.id.in_(t.citizen_ids or [-1]))).all()
    if o.resolve_sos:
        for c in people:
            c.sos_handled_at = now
    if o.mark_safe and data.get("by"):
        by = db.get(m.Citizen, data["by"])
        if by is not None:
            for c in people:
                if c.id == by.id or (by.group_id and c.group_id == by.group_id):
                    c.marked_safe_at = now
    event(db, t, actor, actor_id, o.event, **{k: v for k, v in data.items() if k != "by"})
    _team_status(db, t.team_id)
    if old_team != t.team_id:
        _team_status(db, old_team)
    db.flush()
    notify(db, t, o.notify, o.event)
    live.publish("rescue_task", {"id": t.id, "status": t.status, "event": o.event, "team_id": t.team_id})
    return None


def _team_status(db: Session, team_id: Optional[int]) -> None:
    """busy while the team holds an active task, available again when it holds none (sos / off duty stay)."""
    if not team_id:
        return
    team = db.get(m.Team, team_id)
    if team is None or team.status in ("sos", "off_duty", "backup"):
        return
    db.flush()                                           # sessions do not autoflush: count the task's new status
    active = db.scalar(select(func.count()).select_from(m.RescueTask).where(
        m.RescueTask.team_id == team_id, m.RescueTask.status.in_(rr.WITH_TEAM)))
    team.status = "busy" if active else "available"


def assign(db: Session, t: m.RescueTask, team: Optional[m.Team], official: bool = True) -> Optional[str]:
    """An official assigns (or reassigns, or removes) a team."""
    if t.status in rr.FINAL:
        return f"the task is already {t.status}"
    old = t.team_id
    t.team_id = team.id if team else None
    if team and t.status == rr.OPEN:
        t.status = rr.ASSIGNED
    if not team and t.status in rr.WITH_TEAM:
        t.status = rr.OPEN
    t.question = t.question_at = t.question_deadline = None
    t.team = team.name if team else None
    t.updated_at = clock.now()
    event(db, t, "official", None, "assign" if team else "unassign", team=team.name if team else None,
          previous=old)
    _team_status(db, old)
    _team_status(db, t.team_id)
    db.flush()
    if team:
        notify(db, t, ["citizen", "team"], "assign" if old in (None, team.id) else "reassign")
    live.publish("rescue_task", {"id": t.id, "status": t.status, "event": "assign", "team_id": t.team_id})
    return None


def new_code(db: Session) -> str:
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        if not db.scalar(select(m.Team.id).where(m.Team.code == code)):
            return code


def new_team(db: Session, name: str, kind: str, capacity: int) -> m.Team:
    team = m.Team(name=name, kind=kind, capacity=capacity, code=new_code(db), status="available", created_at=clock.now())
    db.add(team)
    db.flush()
    return team


def post_message(db: Session, sender: str, sender_id: Optional[int], name: str, text: str, via: str,
                 task: Optional[m.RescueTask] = None, team_id: Optional[int] = None) -> m.Message:
    """A message in a task thread (task) or a team channel (team_id): stored, pushed to everyone else."""
    msg = m.Message(task_id=task.id if task else None, team_id=None if task else team_id, sender=sender,
                    sender_id=sender_id, sender_name=(name or "")[:60], text=text[:400], at=clock.now(), via=via)
    db.add(msg)
    db.flush()
    if task is not None:
        task.updated_at = msg.at
        for c in _people(db, task) if sender != "system" else []:       # system notes are for the team + dashboard
            if not (sender == "citizen" and sender_id == c.id):
                _text_citizen(db, c, wire.msg_sms(task.id, msg.id, _from(sender), name, text) if c.smartphone else
                              f"MSG from {name}: {text}"[:300], force=not c.smartphone)
        if task.team_id and sender != "team":
            _text_team(db, task.team_id, wire.msg_sms(task.id, msg.id, _from(sender), name, text))
    elif team_id and sender != "team":
        _text_team(db, team_id, wire.msg_sms(0, msg.id, _from(sender), name, text))
    live.publish("message", {"id": msg.id, "task_id": msg.task_id, "team_id": msg.team_id, "sender": sender})
    return msg


def _people_text(n: int) -> str:
    return f"{n} {'person' if n == 1 else 'people'}"


def _from(sender: str) -> str:
    return {"team": "team", "citizen": "citizen"}.get(sender, "cc")


# ---------- telling people (downlink) ----------

def _people(db: Session, t: m.RescueTask) -> list[m.Citizen]:
    return db.scalars(select(m.Citizen).where(m.Citizen.id.in_(t.citizen_ids or [-1]))).all()


def _text_citizen(db: Session, c: m.Citizen, body: str, force: bool = False) -> None:
    """An SMS for a citizen whose phone is on SMS (or a keypad phone, force). Apps on data get the state."""
    if not c.phone or getattr(c, "sim", False) or not (force or c.last_via == "sms"):
        return
    if body.startswith(wire.SMS_TASK_PREFIX):
        # Several steps in a few seconds (an official acting for a team by radio): only the newest status
        # goes out. Older ones for the same task not yet claimed by a gateway phone are dropped.
        task_id = wire.parse_task_sms(body).task_id
        db.flush()
        for old in db.scalars(select(m.SmsOutbox).where(m.SmsOutbox.phone == c.phone, m.SmsOutbox.status == "queued",
                                                        m.SmsOutbox.body.like(wire.SMS_TASK_PREFIX + "%"))).all():
            if wire.parse_task_sms(old.body).task_id == task_id:
                old.status = "expired"
    db.add(m.SmsOutbox(at=clock.now(), phone=c.phone, body=body[:320], citizen_id=c.id))


def _text_team(db: Session, team_id: int, body: str) -> None:
    """An SMS to every member of a team whose app was last heard by SMS."""
    for mem in db.scalars(select(m.TeamMember).where(m.TeamMember.team_id == team_id, m.TeamMember.revoked.is_(False),
                                                     m.TeamMember.last_via == "sms")).all():
        if mem.phone:
            db.add(m.SmsOutbox(at=clock.now(), phone=mem.phone, body=body[:320]))


def notify(db: Session, t: m.RescueTask, who: Iterable[str], kind: str) -> None:
    team = team_of(db, t)
    who = set(who)
    if "citizen" in who:
        d = team_distance(db, t)
        # an answered question is not asked again (see_team_no keeps it on record to block a dismissal)
        q = None if (t.question_at and t.reply_at and t.reply_at >= t.question_at) else t.question
        for c in _people(db, t):
            if c.smartphone:
                _text_citizen(db, c, wire.task_sms(t.id, t.status, q, d, team.name if team else ""))
            else:
                _text_citizen(db, c, _plain(t, team), force=True)
    if "team" in who and team is not None:
        if kind in ("assign", "reassign"):
            lat, lon = task_target(db, t)
            people = _people(db, t)
            label = (people[0].name if people else "") + (f" +{len(people) - 1}" if len(people) > 1 else "")
            _text_team(db, team.id, wire.assign_sms(t.id, t.kind or "cluster", (t.priority or 0) + (t.priority_boost or 0),
                                                    lat, lon, len(t.citizen_ids or []), label or f"Task {t.id}"))
        elif kind == "marked_safe" or (t.reply and kind.startswith(("rescued_no", "see_team", "cancel", "rescued_yes"))):
            what = {"rescued_no": "says NOT rescued", "see_team_no": "cannot see you", "see_team_yes": "is safe",
                    "rescued_yes": "confirmed the rescue", "cancel_sos": "cancelled the request",
                    "marked_safe": "pressed I'M SAFE"}.get(kind, kind)
            why = REASON_TEXT.get(t.reply_reason or "", "")
            extra = f" ({why})" if why else ""
            ppl = f", {_people_text(t.reply_people)} still there" if t.reply_people else ""
            _text_team(db, team.id, wire.msg_sms(t.id, 0, "cc", "System", f"Task {t.id}: the person {what}{extra}{ppl}"))


def _plain(t: m.RescueTask, team: Optional[m.Team]) -> str:
    """The same news for a keypad phone."""
    name = team.name if team else "A rescue team"
    answered = t.question_at and t.reply_at and t.reply_at >= t.question_at
    if t.question == "confirm" and not answered:
        return "RESCUE: Have you been rescued? Reply YES, or NO and what is wrong."
    if t.question == "see_team" and not answered:
        return f"RESCUE: {name} is at your location and cannot find you. Reply YES if safe, or NO and where you are."
    return {"assigned": f"RESCUE: {name} is coming to you. Stay where you are, keep the phone on.",
            "en_route": f"RESCUE: {name} is on the way.", "on_scene": f"RESCUE: {name} is at your location.",
            "closed": "RESCUE: Your rescue is complete. Stay safe.", "open": "RESCUE: Your help request is waiting for a team.",
            "dismissed": "RESCUE: The team could not find you. Send HELP again if you still need help.",
            "cancelled": "RESCUE: Help request cancelled."}.get(t.status, STATUS_TEXT.get(t.status, ""))[:160]


# ---------- state for the phones ----------

def citizen_state(db: Session, c: m.Citizen, em: Optional[m.Emergency]) -> Optional[dict]:
    """`t` in the citizen's sync state (docs/RESCUE_CONTRACT.md)."""
    t = citizen_task(db, c, em)
    if t is None:
        return None
    team = team_of(db, t)
    d = team_distance(db, t)
    msgs = []
    for x in messages(db, task_id=t.id, limit=5):
        f = "me" if (x.sender == "citizen" and x.sender_id == c.id) else ("system" if x.sender == "system" else _from(x.sender))
        msgs.append({"id": x.id, "f": f, "n": x.sender_name, "x": x.text, "at": x.at.isoformat()})
    answered = t.question_at is not None and t.reply_at is not None and t.reply_at >= t.question_at
    return {"id": t.id, "st": t.status, "k": t.kind, "tm": team.name if team else None, "tk": team.kind if team else None,
            "d": int(round(d / 50.0) * 50) if d is not None else None, "q": None if answered else t.question,
            "qd": t.question_deadline.isoformat() if t.question_deadline else None, "m": msgs}


def team_state(db: Session, mem: m.TeamMember) -> dict:
    team = db.get(m.Team, mem.team_id)
    em = db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True))).first()
    now = clock.now()
    tasks = []
    # Only the active emergency's tasks: a task left open when an emergency was ended or switched off
    # must not stay on the team's phone.
    for t in db.scalars(select(m.RescueTask).where(m.RescueTask.team_id == team.id, m.RescueTask.status.in_(rr.ACTIVE),
                                                   m.RescueTask.emergency_id == (em.id if em else -1))
                        .order_by((m.RescueTask.priority + m.RescueTask.priority_boost).desc())).all():
        lat, lon = task_target(db, t)
        ppl = []
        for c in _people(db, t):
            p = person_position(db, c.id)
            last_ping = db.scalars(select(m.Ping).where(m.Ping.citizen_id == c.id).order_by(m.Ping.sent_at.desc())).first()
            ppl.append({"id": c.id, "name": c.name, "age": c.age, "gender": c.gender, "phone": c.phone,
                        "blood_group": c.blood_group, "medical_notes": c.medical_notes,
                        "needs": {"elderly": c.elderly or 0, "disabled": c.disabled or 0, "pregnant": c.pregnant or 0},
                        "fix": {"lat": round(p[0], 5), "lon": round(p[1], 5), "at": p[2].isoformat()} if p else None,
                        "battery": last_ping.battery_pct if last_ping else None})
        label = (ppl[0]["name"] if ppl else "") + (f" +{len(ppl) - 1}" if len(ppl) > 1 else "")
        tasks.append({
            "id": t.id, "kind": t.kind or "cluster", "status": t.status,
            "priority": round((t.priority or 0) + (t.priority_boost or 0), 1),
            "lat": round(lat, 5), "lon": round(lon, 5), "label": label or f"Task {t.id}",
            "households": len({c.group_id or -c.id for c in _people(db, t)}), "reasons": t.reasons or [], "people": ppl,
            "question": {"kind": t.question, "asked_at": t.question_at.isoformat() if t.question_at else None,
                         "deadline": t.question_deadline.isoformat() if t.question_deadline else None} if t.question else None,
            "reply": {"kind": t.reply, "reason": t.reply_reason, "people_left": t.reply_people,
                      "at": t.reply_at.isoformat()} if t.reply else None,
            "dismiss_allowed": rr.dismiss_allowed(view(t), now),
            "messages": [_msg_json(x) for x in messages(db, task_id=t.id)],
            "updated_at": t.updated_at.isoformat() if t.updated_at else None})
    state = {"team": {"id": team.id, "name": team.name, "kind": team.kind, "capacity": team.capacity, "status": team.status},
             "emergency": {"id": em.id, "name": em.name} if em else None, "tasks": tasks,
             "channel": [_msg_json(x) for x in messages(db, team_id=team.id)]}
    # dismiss_allowed flips at the deadline without any other change: keep it out of v and let the app
    # count down to the deadline itself (the server checks again when the team taps Dismiss).
    stable = json.dumps({**state, "tasks": [{**x, "dismiss_allowed": None} for x in tasks]}, sort_keys=True, default=str)
    state["v"] = zlib.crc32(stable.encode()) & 0x7FFFFFFF
    return state


def _msg_json(x: m.Message) -> dict:
    return {"id": x.id, "from": _from(x.sender) if x.sender != "system" else "system", "name": x.sender_name,
            "text": x.text, "at": x.at.isoformat(), "via": x.via}


# ---------- uplink from the phones ----------

def citizen_uplink(db: Session, c: m.Citizen, em: Optional[m.Emergency], u: wire.Uplink, source: str) -> list[str]:
    """REPLY and MSG fields of a citizen's packet. Returns refusal texts (the app shows them)."""
    errors = []
    task = None
    if u.reply or u.msg:
        task = db.get(m.RescueTask, u.reply_task or u.msg_task) if (u.reply_task or u.msg_task) else None
        if task is None or c.id not in (task.citizen_ids or []):
            task = citizen_task(db, c, em, include_recent=False)
    if u.reply:
        kind = wire.REPLY_KINDS.get(u.reply)
        if task is None:
            errors.append("no rescue to answer")
        else:
            task.reply, task.reply_reason = kind, wire.REPLY_REASONS.get(u.reply_reason) or None
            task.reply_people, task.reply_at, task.reply_by = u.reply_people, clock.now(), c.id
            note = u.note if (u.reply_reason == 8 and u.note) else None
            err = apply(db, task, rr.citizen_reply(view(task), kind, clock.now(), c.sos_at), "citizen", c.id,
                        reason=task.reply_reason, people=u.reply_people, note=note, via=source, by=c.id)
            if err:
                errors.append(err)
            elif kind in ("rescued_no", "see_team_no"):
                why = REASON_TEXT.get(task.reply_reason or "", "")
                post_message(db, "system", None, "System",
                             f"{c.name}: {'not rescued' if kind == 'rescued_no' else 'cannot see the team'}"
                             f"{' - ' + why if why else ''}{f', {_people_text(u.reply_people)} still there' if u.reply_people else ''}"
                             f"{' - ' + note if note else ''}", source, task=task)
    if u.msg:
        if task is None:
            errors.append("messages go to your rescue team once help is on the way")
        else:
            post_message(db, "citizen", c.id, c.name or "Citizen", u.msg, source, task=task)
    return errors


def team_uplink(db: Session, mem: m.TeamMember, u: wire.Uplink, source: str) -> dict:
    """A team phone's packet (HTTP or SMS): fixes, an ACTION, a MSG. Exactly once by seq."""
    now = clock.now()
    duplicate = u.seq != 0 and u.seq <= (mem.uplink_seq or 0)
    team = db.get(m.Team, mem.team_id)
    errors: list[str] = []
    if not duplicate:
        if u.fixes:
            f = max(u.fixes, key=lambda x: x.at)
            mem.last_lat, mem.last_lon, mem.last_fix_at = f.lat, f.lon, f.at
        if u.battery_pct is not None:
            mem.battery = u.battery_pct
        if u.action:
            errors += _team_action(db, mem, team, u, source)
        if u.msg:
            task = db.get(m.RescueTask, u.msg_task) if u.msg_task else None
            if task is not None and task.team_id != team.id:
                errors.append("that task is not yours")
            else:
                post_message(db, "team", mem.id, f"{team.name} ({mem.name})", u.msg, source, task=task, team_id=team.id)
        if u.seq:
            mem.uplink_seq = u.seq
    mem.last_seen_at, mem.last_via = now, source
    db.commit()
    if u.fixes and not duplicate:
        live.publish("team_pos", {"id": team.id, "lat": mem.last_lat, "lon": mem.last_lon}, wake=team_task_people(db, team.id))
    state = team_state(db, mem)
    active = any(t["status"] in rr.WITH_TEAM for t in state["tasks"])
    out = {"a": u.seq, "n": TEAM_N_ACTIVE if active else TEAM_N_IDLE, "v": state["v"]}
    if duplicate:
        out["dup"] = True
    if errors:
        out["e"] = errors
    if u.state_v != state["v"]:
        out["s"] = state
    return out


def _team_action(db: Session, mem: m.TeamMember, team: m.Team, u: wire.Uplink, source: str) -> list[str]:
    action = wire.ACTIONS.get(u.action)
    now = clock.now()
    if action in ("need_backup", "team_sos", "available", "off_duty"):
        team.status = {"need_backup": "backup", "team_sos": "sos", "available": "available", "off_duty": "off_duty"}[action]
        team.status_at = now
        if action == "available":
            _team_status(db, team.id)
        text = {"need_backup": "NEEDS BACKUP", "team_sos": "TEAM SOS: the team itself is in danger",
                "available": "is available", "off_duty": "is off duty"}[action]
        post_message(db, "system", None, "System", f"{team.name} {text}" + (f": {u.note}" if u.note else ""), source,
                     team_id=team.id)
        live.publish("team_alert", {"id": team.id, "action": action, "lat": mem.last_lat, "lon": mem.last_lon})
        return []
    t = db.get(m.RescueTask, u.action_task) if u.action_task else None
    if t is None or t.team_id != team.id:
        return ["that task is not assigned to your team"]
    data = {"member": mem.name, "via": source}
    if action == "rescued":
        t.rescued_count = u.action_count
        t.dropoff_shelter_id = u.action_place or None
        data.update(count=u.action_count, dropoff=u.action_place or None)
    if action == "dismiss":
        why = wire.DISMISS_REASONS.get(u.action_reason, "other")
        t.dismiss_reason = (why + (f": {u.note}" if u.note else ""))[:160]
        data.update(reason=t.dismiss_reason)
    if action == "cant_reach":
        data.update(reason=wire.CANT_REACH_REASONS.get(u.action_reason, "other") + (f": {u.note}" if u.note else ""))
    err = apply(db, t, rr.team_action(view(t), action, now), "team", mem.id, **data)
    if err:
        return [err]
    if action == "rescued" and u.action_place:
        _drop_off(db, t, u.action_place)
    if action == "cant_reach":
        post_message(db, "system", None, "System", f"{team.name} cannot reach task {t.id}: {data['reason']}", source, team_id=team.id)
    return []


def _drop_off(db: Session, t: m.RescueTask, shelter_id: int) -> None:
    """Everyone the team brought to a shelter is checked in there."""
    if db.get(m.Shelter, shelter_id) is None:
        return
    now = clock.now()
    for c in _people(db, t):
        if not db.scalar(select(m.CheckIn.id).where(m.CheckIn.emergency_id == t.emergency_id, m.CheckIn.citizen_id == c.id).limit(1)):
            db.add(m.CheckIn(emergency_id=t.emergency_id, citizen_id=c.id, shelter_id=shelter_id, method="team", at=now))
    live.publish("checkin", {"task_id": t.id, "shelter_id": shelter_id})


# ---------- hooks from elsewhere ----------

def on_checkin(db: Session, c: m.Citizen) -> None:
    """A check-in at a shelter counts as confirmation for a rescue waiting for it."""
    for t in tasks_with(db, c.id):
        if t.status in rr.ACTIVE:
            o = rr.checked_in(view(t))
            if o:
                apply(db, t, o, "system", None, citizen=c.id)


def on_safe(db: Session, c: m.Citizen, source: str) -> None:
    """I'M SAFE during a rescue: the person's own task closes (team freed, dashboard told); a task for
    several people stays open and the team reads who is safe in its thread."""
    for t in tasks_with(db, c.id):
        if t.status not in rr.ACTIVE:
            continue
        if len(t.citizen_ids or []) <= 1:
            o = rr.marked_safe(view(t))
            if o:
                apply(db, t, o, "citizen", c.id, via=source)
        else:
            post_message(db, "system", None, "System", f"{c.name or 'A person'} pressed I'M SAFE", source, task=t)


def on_heard(db: Session, c: m.Citizen, em: m.Emergency, heard_at: datetime, sheltered: bool) -> None:
    """A dismissed SOS comes back when the phone is heard again from outside a shelter."""
    if sheltered:
        return
    for t in tasks_with(db, c.id):
        if t.emergency_id == em.id and rr.should_reopen(t.status, t.closed_at, heard_at):
            t.status, t.team_id, t.closed_at = rr.OPEN, None, None
            t.question = t.question_at = t.question_deadline = None
            t.priority_boost = (t.priority_boost or 0) + 100
            t.reopened = (t.reopened or 0) + 1
            t.updated_at = clock.now()
            c.sos_at = clock.now()                       # the SOS is active again
            event(db, t, "system", None, "reopened", reason="the phone was heard again after the dismissal")
            live.publish("rescue_task", {"id": t.id, "status": t.status, "event": "reopened"})
            break


def keypad_reply(db: Session, c: m.Citizen, em: Optional[m.Emergency], text: str) -> Optional[str]:
    """YES / NO <text> / MSG <text> from a keypad phone with a rescue going on. Returns the reply text."""
    t = citizen_task(db, c, em, include_recent=False)
    word, _, rest = text.strip().partition(" ")
    word = word.upper()
    if t is None or word not in ("YES", "NO", "MSG"):
        return None
    if word == "MSG":
        post_message(db, "citizen", c.id, c.name or "Citizen", rest.strip() or "(empty)", "sms", task=t)
        return "Message sent to your rescue team."
    q = t.question or "confirm"
    kind = ("rescued_yes" if q == "confirm" else "see_team_yes") if word == "YES" else ("rescued_no" if q == "confirm" else "see_team_no")
    t.reply, t.reply_reason, t.reply_at, t.reply_by = kind, ("other" if rest.strip() else None), clock.now(), c.id
    err = apply(db, t, rr.citizen_reply(view(t), kind, clock.now(), c.sos_at), "citizen", c.id, note=rest.strip()[:120] or None,
                via="sms", by=c.id)
    if err:
        return f"Could not update: {err}."
    if word == "NO":
        post_message(db, "system", None, "System", f"{c.name}: {'not rescued' if q == 'confirm' else 'cannot see the team'}"
                     f"{' - ' + rest.strip() if rest.strip() else ''}", "sms", task=t)
        return "Thank you. The team has been told and will keep looking."
    return "Thank you. Stay safe."
