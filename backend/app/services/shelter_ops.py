"""Shelter operations: who is inside, the jobs a shelter needs, asking people to help, the desk.

Rules live in core/shelter_ops.py. Here: the DB (check-ins / check-outs, skills, role requests,
requests box) and telling people (app state `sr` / `in`, SMS for SMS and keypad phones).
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import shelter_ops as so
from . import clock, engine, live, rescue

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
OPEN_ASK = ("asked",)
HOLDING = ("asked", "accepted")


def _ist(t: datetime) -> str:
    return (t + timedelta(hours=5, minutes=30)).strftime("%H:%M")


def new_code(db: Session) -> str:
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        if not db.scalar(select(m.Shelter.id).where(m.Shelter.desk_code == code)) and \
                not db.scalar(select(m.Team.id).where(m.Team.code == code)):
            return code


# ---------- who is inside ----------

def present_ids(db: Session, em: m.Emergency, shelter_id: int) -> list[int]:
    return [c for c, s in engine.checked_in(db, em).items() if s == shelter_id]


def skills_of(db: Session, ids: list[int]) -> dict[int, list[m.CitizenSkill]]:
    out: dict[int, list] = {}
    for s in db.scalars(select(m.CitizenSkill).where(m.CitizenSkill.citizen_id.in_(ids or [-1]))).all():
        out.setdefault(s.citizen_id, []).append(s)
    return out


def crowd(people: list[m.Citizen]) -> so.Crowd:
    return so.Crowd(len(people), sum(1 for c in people if c.age is not None and c.age < 14),
                    sum((c.elderly or 0) + (c.disabled or 0) for c in people) +
                    sum(1 for c in people if c.age is not None and c.age >= 70 and not c.elderly))


def assignments(db: Session, shelter_id: int, statuses=HOLDING) -> list[m.RoleAssignment]:
    return db.scalars(select(m.RoleAssignment).where(m.RoleAssignment.shelter_id == shelter_id,
                                                     m.RoleAssignment.status.in_(statuses))
                      .order_by(m.RoleAssignment.asked_at)).all()


def _persons(db: Session, people: list[m.Citizen], shelter_id: int) -> list[so.Person]:
    sk = skills_of(db, [c.id for c in people])
    held = {a.citizen_id: a for a in assignments(db, shelter_id)}
    done = dict(db.execute(select(m.RoleAssignment.citizen_id, func.count()).where(
        m.RoleAssignment.citizen_id.in_([c.id for c in people] or [-1]), m.RoleAssignment.status == "done")
        .group_by(m.RoleAssignment.citizen_id)).all())
    out = []
    for c in people:
        a = held.get(c.id)
        out.append(so.Person(c.id, c.name or f"#{c.id}", c.age, {s.skill for s in sk.get(c.id, [])},
                             {s.skill for s in sk.get(c.id, []) if s.verified_at}, bool(c.volunteer),
                             busy=a is not None and a.status == "accepted", asked_role=a.role if a and a.status == "asked" else None,
                             shifts_done=done.get(c.id, 0)))
    return out


def staffing(db: Session, em: m.Emergency, sh: m.Shelter, with_people: bool = False) -> dict:
    ids = present_ids(db, em, sh.id)
    people = db.scalars(select(m.Citizen).where(m.Citizen.id.in_(ids or [-1]))).all()
    cr = crowd(people)
    need = so.needs(cr)
    held = assignments(db, sh.id)
    filled: dict[str, int] = {}
    for a in held:
        if a.status == "accepted":
            filled[a.role] = filled.get(a.role, 0) + 1
    gap = so.gaps(need, filled)
    persons = _persons(db, people, sh.id)
    cands = {k: [{"id": p.id, "name": p.name, "why": why} for p, why in so.candidates(so.ROLE_BY_KEY[k], persons)]
             for k in gap}
    pool: dict[str, int] = {}
    for p in persons:
        for s in p.skills:
            pool[s] = pool.get(s, 0) + 1
    med_people = sum(1 for p in persons if p.skills & so.MEDICAL)
    out = {"shelter_id": sh.id, "name": sh.name, "capacity": sh.capacity, "occupants": cr.occupants, "children": cr.children,
           "elderly": cr.elderly,
           "roles": [{"key": r.key, "label": r.label, "needed": need.get(r.key, 0), "filled": filled.get(r.key, 0),
                      "asked": sum(1 for a in held if a.role == r.key and a.status == "asked"),
                      "gap": gap.get(r.key, 0), "candidates": cands.get(r.key, [])} for r in so.ROLES if need.get(r.key)],
           "staffed_pct": round(100 * sum(min(filled.get(k, 0), n) for k, n in need.items()) / sum(need.values())) if need else 100,
           "gaps": sum(gap.values()), "skills": pool, "volunteers": sum(1 for p in persons if p.volunteer),
           "medical_people": med_people, "medical_spare": max(0, med_people - need.get("medical", 0)),
           "medical_gap": gap.get("medical", 0),
           "open_requests": db.scalar(select(func.count(m.ShelterRequest.id)).where(m.ShelterRequest.shelter_id == sh.id,
                                                                                   m.ShelterRequest.status == "open"))}
    if with_people:
        sk = skills_of(db, ids)
        role_of = {a.citizen_id: a for a in held}
        groups = {g.id: g.code for g in db.scalars(select(m.Group).where(m.Group.id.in_({c.group_id for c in people if c.group_id} or {-1}))).all()}
        out["people"] = [{"id": c.id, "name": c.name, "age": c.age, "phone": c.phone, "family": groups.get(c.group_id),
                          "needs": {"elderly": c.elderly or 0, "disabled": c.disabled or 0, "pregnant": c.pregnant or 0},
                          "medical_notes": c.medical_notes,
                          "skills": [{"skill": s.skill, "label": so.SKILLS.get(s.skill, s.skill), "verified": s.verified_at is not None}
                                     for s in sk.get(c.id, [])], "volunteer": bool(c.volunteer),
                          "role": ({"id": role_of[c.id].id, "role": role_of[c.id].role, "status": role_of[c.id].status}
                                   if c.id in role_of else None)} for c in sorted(people, key=lambda x: (x.name or ""))]
        out["assignments"] = [_assignment_json(db, a) for a in held]
        out["requests"] = [{"id": r.id, "kind": r.kind, "text": r.text, "at": r.at, "citizen": r.citizen_id, "status": r.status}
                           for r in db.scalars(select(m.ShelterRequest).where(m.ShelterRequest.shelter_id == sh.id)
                                               .order_by(m.ShelterRequest.status, m.ShelterRequest.at.desc()).limit(50)).all()]
        out["desk_code"] = sh.desk_code
        out["supplies"] = sh.supplies or {}
    return out


def _assignment_json(db: Session, a: m.RoleAssignment) -> dict:
    c = db.get(m.Citizen, a.citizen_id)
    return {"id": a.id, "citizen_id": a.citizen_id, "name": c.name if c else "(deleted)", "role": a.role,
            "label": so.ROLE_BY_KEY[a.role].label if a.role in so.ROLE_BY_KEY else a.role, "status": a.status,
            "asked_at": a.asked_at, "shift_start": a.shift_start, "shift_end": a.shift_end}


# ---------- asking people to help ----------

def ask(db: Session, em: m.Emergency, sh: m.Shelter, citizen_id: int, role: str, by: str = "desk") -> m.RoleAssignment:
    if role not in so.ROLE_BY_KEY:
        raise ValueError("unknown job")
    c = db.get(m.Citizen, citizen_id)
    if c is None or citizen_id not in present_ids(db, em, sh.id):
        raise ValueError("that person is not checked in at this shelter")
    if c.age is not None and c.age < 18:
        raise ValueError("people under 18 are not asked to work")
    if db.scalar(select(m.RoleAssignment.id).where(m.RoleAssignment.citizen_id == citizen_id, m.RoleAssignment.status.in_(HOLDING))):
        raise ValueError("already asked or holding a job")
    now = clock.now()
    start, end = so.shift_window(now)
    a = m.RoleAssignment(shelter_id=sh.id, citizen_id=citizen_id, role=role, status="asked", asked_at=now, asked_by=by,
                         shift_start=max(start, now), shift_end=end)
    db.add(a)
    db.flush()
    label = so.ROLE_BY_KEY[role].label
    rescue._text_citizen(db, c, f"{sh.name.replace('DEMO ', '')} needs your help: {label}, {_ist(a.shift_start)}-{_ist(a.shift_end)}. "
                                f"Please tell the desk if you can help.", force=not c.smartphone)
    live.publish("shelter_ops", {"shelter": sh.id})
    return a


def fill(db: Session, em: m.Emergency, sh: m.Shelter, by: str = "desk") -> list[int]:
    """Ask people for every open place. Pass 1: skills to the jobs they fit (scarce jobs first:
    medical, power ...). Pass 2: willing adults for what is still open."""
    st = staffing(db, em, sh)
    generic = ("willing to volunteer", "has skills, can help")
    order = sorted(st["roles"], key=lambda r: (so.ROLE_BY_KEY[r["key"]].open_to_all, r["key"]))
    missing = {r["key"]: r["gap"] - r["asked"] for r in st["roles"]}
    made, used = [], set()
    for skilled in (True, False):
        for r in order:
            for cand in r["candidates"]:
                if missing[r["key"]] <= 0:
                    break
                if cand["id"] in used or ((cand["why"] in generic) == skilled):
                    continue
                try:
                    made.append(ask(db, em, sh, cand["id"], r["key"], by).id)
                    used.add(cand["id"])
                    missing[r["key"]] -= 1
                except ValueError:
                    continue
    db.commit()
    return made


def answer(db: Session, a: m.RoleAssignment, status: str) -> None:
    a.status, a.answered_at = status, clock.now()
    db.commit()
    live.publish("shelter_ops", {"shelter": a.shelter_id})


def citizen_state(db: Session, c: m.Citizen, em: m.Emergency) -> dict:
    """`in` (the shelter this person is checked in at) and `sr` (help requests for them) for the sync state."""
    out = {}
    sid = engine.checked_in(db, em).get(c.id)
    if sid:
        sh = db.get(m.Shelter, sid)
        out["in"] = {"id": sid, "n": sh.name.replace("DEMO ", "") if sh else ""}
    rows = db.scalars(select(m.RoleAssignment).where(m.RoleAssignment.citizen_id == c.id, m.RoleAssignment.status.in_(HOLDING))).all()
    if rows:
        out["sr"] = [{"id": a.id, "r": a.role, "rl": so.ROLE_BY_KEY[a.role].label if a.role in so.ROLE_BY_KEY else a.role,
                      "s": a.status, "st": a.shift_start.isoformat() if a.shift_start else None,
                      "en": a.shift_end.isoformat() if a.shift_end else None} for a in rows]
    return out


# ---------- check-in at the desk, check-out ----------

def desk_checkin(db: Session, em: m.Emergency, sh: m.Shelter, phone: Optional[str], family_code: Optional[str]) -> list[int]:
    people = []
    if phone:
        c = db.scalars(select(m.Citizen).where(m.Citizen.phone == phone)).first()
        if c is None:
            raise ValueError("no one registered with that phone number")
        people = [c]
    elif family_code:
        g = db.scalars(select(m.Group).where(m.Group.code == family_code.strip().upper())).first()
        if g is None:
            raise ValueError("family code not found")
        people = db.scalars(select(m.Citizen).where(m.Citizen.group_id == g.id)).all()
    now = clock.now()
    for c in people:
        db.add(m.CheckIn(emergency_id=em.id, citizen_id=c.id, shelter_id=sh.id, method="official", at=now))
    db.flush()
    for c in people:
        rescue.on_checkin(db, c)                 # a rescue waiting for this person's confirmation closes
    db.commit()
    live.publish("checkin", {"shelter": sh.id, "n": len(people)})
    return [c.id for c in people]


def checkout(db: Session, em: m.Emergency, c: m.Citizen, method: str, shelter_id: Optional[int] = None) -> Optional[int]:
    sid = shelter_id or engine.checked_in(db, em).get(c.id)
    if not sid:
        return None
    now = clock.now()
    db.add(m.CheckOut(emergency_id=em.id, citizen_id=c.id, shelter_id=sid, method=method, at=now))
    for a in db.scalars(select(m.RoleAssignment).where(m.RoleAssignment.citizen_id == c.id, m.RoleAssignment.status.in_(HOLDING))).all():
        a.status, a.answered_at = "left", now
    db.commit()
    live.publish("checkin", {"shelter": sid, "out": c.id})
    return sid


# ---------- overview for the dashboard ----------

def overview(db: Session, em: m.Emergency) -> dict:
    shelters = db.scalars(select(m.Shelter).where(m.Shelter.status == "open")).all()
    rows = []
    for sh in shelters:
        st = staffing(db, em, sh)
        if st["occupants"] == 0 and not st["open_requests"]:
            continue
        rows.append(st)
    moves = so.transfers([{"id": r["shelter_id"], "name": r["name"], "gap": r["medical_gap"], "spare": r["medical_spare"]} for r in rows])
    # registered skills across everyone in this emergency (also the rescue side: boats, swimmers, fishers)
    pool = dict(db.execute(select(m.CitizenSkill.skill, func.count()).group_by(m.CitizenSkill.skill)).all())
    return {"shelters": sorted(rows, key=lambda r: (-r["gaps"], -r["occupants"])), "transfers": moves,
            "skills_registered": [{"skill": k, "label": so.SKILLS.get(k, k), "people": v, "rescue": k in so.RESCUE_SKILLS}
                                  for k, v in sorted(pool.items(), key=lambda x: -x[1])],
            "catalogue": [{"key": k, "label": v} for k, v in so.SKILLS.items()],
            "roles": [{"key": r.key, "label": r.label} for r in so.ROLES]}


def set_skills(db: Session, c: m.Citizen, skills: list[str], volunteer: Optional[bool], languages: Optional[str]) -> list[str]:
    keep = {s for s in skills if s in so.SKILLS}
    old = {s.skill: s for s in db.scalars(select(m.CitizenSkill).where(m.CitizenSkill.citizen_id == c.id)).all()}
    for k, row in old.items():
        if k not in keep:
            db.delete(row)
    for k in keep - set(old):
        db.add(m.CitizenSkill(citizen_id=c.id, skill=k))
    if volunteer is not None:
        c.volunteer = volunteer
    if languages is not None:
        c.languages = languages[:80]
    db.commit()
    return sorted(keep)
