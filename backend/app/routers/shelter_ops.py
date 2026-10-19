"""Shelter operations: skills, jobs, the desk page, check-out, requests (services/shelter_ops.py).

Three kinds of callers:
  citizen app   X-Citizen-Token  /api/citizens/skills, /roles/{id}, /checkout, /shelter-requests
  shelter desk  X-Shelter-Code   /api/desk ...   (the manager's web page, opened with the shelter's code)
  officials     X-Official-Key   /api/ops/shelter-ops, /api/shelters/{id}/desk-code, and the desk calls with ?shelter_id=
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import shelter_ops as so
from ..db import get_db
from ..services import clock, engine, live, shelter_ops
from .common import OFFICIAL, current_citizen, official_key_ok

router = APIRouter(tags=["shelter-ops"])


def _em(db: Session) -> m.Emergency:
    em = engine.active_emergency(db)
    if em is None:
        raise HTTPException(409, "no active emergency")
    return em


# ---------- citizen app ----------

class SkillsIn(BaseModel):
    skills: list[str] = []
    volunteer: Optional[bool] = None
    languages: Optional[str] = Field(default=None, max_length=80)


@router.get("/api/citizens/skills")
def my_skills(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    mine = db.scalars(select(m.CitizenSkill).where(m.CitizenSkill.citizen_id == c.id)).all()
    return {"skills": [s.skill for s in mine], "volunteer": bool(c.volunteer), "languages": c.languages,
            "catalogue": [{"key": k, "label": v} for k, v in so.SKILLS.items()]}


@router.put("/api/citizens/skills")
def put_skills(body: SkillsIn, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    c = db.merge(c)
    return {"skills": shelter_ops.set_skills(db, c, body.skills, body.volunteer, body.languages)}


class AnswerIn(BaseModel):
    accept: bool


@router.post("/api/citizens/roles/{aid}")
def answer_role(aid: int, body: AnswerIn, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    a = db.get(m.RoleAssignment, aid)
    if a is None or a.citizen_id != c.id:
        raise HTTPException(404)
    if a.status != "asked":
        raise HTTPException(409, f"already {a.status}")
    shelter_ops.answer(db, a, "accepted" if body.accept else "declined")
    return {"status": a.status}


@router.post("/api/citizens/checkout")
def citizen_checkout(c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    sid = shelter_ops.checkout(db, _em(db), db.merge(c), "app")
    if sid is None:
        raise HTTPException(409, "not checked in at a shelter")
    return {"shelter_id": sid}


class RequestIn(BaseModel):
    kind: str = Field(default="other", pattern="^(supplies|medical|sanitation|other)$")
    text: str = Field(min_length=1, max_length=200)


@router.post("/api/citizens/shelter-requests")
def citizen_request(body: RequestIn, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    sid = engine.checked_in(db, _em(db)).get(c.id)
    if sid is None:
        raise HTTPException(409, "requests go to the shelter you are checked in at")
    r = m.ShelterRequest(shelter_id=sid, citizen_id=c.id, kind=body.kind, text=body.text.strip(), at=clock.now())
    db.add(r)
    db.commit()
    live.publish("shelter_ops", {"shelter": sid})
    return {"id": r.id}


# ---------- the shelter desk (manager's page) ----------

def desk_shelter(x_shelter_code: Optional[str] = Header(None), x_official_key: Optional[str] = Header(None),
                 shelter_id: Optional[int] = Query(None), db: Session = Depends(get_db)) -> m.Shelter:
    if x_shelter_code:
        sh = db.scalars(select(m.Shelter).where(m.Shelter.desk_code == x_shelter_code.strip().upper())).first()
        if sh is None:
            raise HTTPException(401, "unknown shelter code: ask the command center for the current code")
        return sh
    if shelter_id is not None and official_key_ok(x_official_key):
        sh = db.get(m.Shelter, shelter_id)
        if sh is None:
            raise HTTPException(404)
        return sh
    raise HTTPException(401, "shelter code needed")


@router.get("/api/desk")
def desk_state(sh: m.Shelter = Depends(desk_shelter), db: Session = Depends(get_db)):
    em = _em(db)
    return {"emergency": em.name, **shelter_ops.staffing(db, em, sh, with_people=True),
            "catalogue": [{"key": k, "label": v} for k, v in so.SKILLS.items()],
            "role_list": [{"key": r.key, "label": r.label} for r in so.ROLES]}


class DeskCheckIn(BaseModel):
    phone: Optional[str] = Field(default=None, pattern=r"^[6-9]\d{9}$")
    family_code: Optional[str] = Field(default=None, max_length=12)


@router.post("/api/desk/checkin")
def desk_checkin(body: DeskCheckIn, sh: m.Shelter = Depends(desk_shelter), db: Session = Depends(get_db)):
    if not body.phone and not body.family_code:
        raise HTTPException(422, "phone or family code")
    try:
        ids = shelter_ops.desk_checkin(db, _em(db), sh, body.phone, body.family_code)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return {"checked_in": ids}


class CitizenRef(BaseModel):
    citizen_id: int


@router.post("/api/desk/checkout")
def desk_checkout(body: CitizenRef, sh: m.Shelter = Depends(desk_shelter), db: Session = Depends(get_db)):
    c = db.get(m.Citizen, body.citizen_id)
    if c is None or shelter_ops.checkout(db, _em(db), c, "desk", sh.id) is None:
        raise HTTPException(404, "not checked in here")
    return {"ok": True}


class AskIn(BaseModel):
    citizen_id: int
    role: str


@router.post("/api/desk/ask")
def desk_ask(body: AskIn, sh: m.Shelter = Depends(desk_shelter), db: Session = Depends(get_db)):
    try:
        a = shelter_ops.ask(db, _em(db), sh, body.citizen_id, body.role)
    except ValueError as e:
        raise HTTPException(409, str(e))
    db.commit()
    return {"id": a.id}


@router.post("/api/desk/fill")
def desk_fill(sh: m.Shelter = Depends(desk_shelter), db: Session = Depends(get_db)):
    return {"asked": shelter_ops.fill(db, _em(db), sh)}


class StatusIn(BaseModel):
    status: str = Field(pattern="^(accepted|declined|done|cancelled)$")


@router.post("/api/desk/assignments/{aid}")
def desk_assignment(aid: int, body: StatusIn, sh: m.Shelter = Depends(desk_shelter), db: Session = Depends(get_db)):
    a = db.get(m.RoleAssignment, aid)
    if a is None or a.shelter_id != sh.id:
        raise HTTPException(404)
    shelter_ops.answer(db, a, body.status)
    return {"status": a.status}


class VerifyIn(BaseModel):
    citizen_id: int
    skill: str


@router.post("/api/desk/verify")
def desk_verify(body: VerifyIn, sh: m.Shelter = Depends(desk_shelter), db: Session = Depends(get_db)):
    s = db.scalars(select(m.CitizenSkill).where(m.CitizenSkill.citizen_id == body.citizen_id, m.CitizenSkill.skill == body.skill)).first()
    if s is None:
        raise HTTPException(404)
    s.verified_at, s.verified_by = clock.now(), f"desk {sh.id}"
    db.commit()
    return {"ok": True}


@router.post("/api/desk/requests/{rid}/done")
def desk_request_done(rid: int, sh: m.Shelter = Depends(desk_shelter), db: Session = Depends(get_db)):
    r = db.get(m.ShelterRequest, rid)
    if r is None or r.shelter_id != sh.id:
        raise HTTPException(404)
    r.status = "done"
    db.commit()
    return {"ok": True}


class DeskShelterPatch(BaseModel):
    capacity: Optional[int] = Field(default=None, ge=0, le=20000)
    supplies: Optional[dict] = None


@router.patch("/api/desk/shelter")
def desk_patch(body: DeskShelterPatch, sh: m.Shelter = Depends(desk_shelter), db: Session = Depends(get_db)):
    if body.capacity is not None:
        sh.capacity = body.capacity                 # e.g. the ground floor flooded: fewer usable places
    if body.supplies is not None:
        sh.supplies = {**(sh.supplies or {}), **body.supplies, "updated_at": clock.now().isoformat()}
    db.commit()
    live.publish("shelter", {"id": sh.id})
    return {"ok": True}


# ---------- officials ----------

@router.post("/api/shelters/{sid}/desk-code", dependencies=OFFICIAL)
def make_desk_code(sid: int, db: Session = Depends(get_db)):
    sh = db.get(m.Shelter, sid)
    if sh is None:
        raise HTTPException(404)
    sh.desk_code = shelter_ops.new_code(db)          # a new code replaces the old one (lost phone)
    db.commit()
    return {"code": sh.desk_code}


@router.get("/api/ops/shelter-ops", dependencies=OFFICIAL)
def ops_overview(db: Session = Depends(get_db)):
    return shelter_ops.overview(db, _em(db))
