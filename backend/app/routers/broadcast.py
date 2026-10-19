"""Broadcast messages with a cost preview (services/broadcast.py)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import models as m
from ..db import get_db
from ..services import broadcast, engine
from .common import OFFICIAL, current_citizen

router = APIRouter(tags=["broadcast"])


class BroadcastIn(BaseModel):
    target: str = Field(pattern="^(all|zone|area|shelter|teams|no_contact|no_shelter)$")
    text: str = Field(min_length=1, max_length=480)
    level: str = Field(default="info", pattern="^(info|warning|urgent)$")
    zone_id: Optional[int] = None
    shelter_id: Optional[int] = None
    area: Optional[list[tuple[float, float]]] = None      # [[lat, lon], ...] for target "area"


def _kw(b: BroadcastIn) -> dict:
    return {"zone_id": b.zone_id, "shelter_id": b.shelter_id, "area": b.area}


def _em(db: Session) -> m.Emergency:
    em = engine.active_emergency(db)
    if em is None:
        raise HTTPException(409, "no active emergency")
    return em


@router.get("/api/ops/broadcasts", dependencies=OFFICIAL)
def list_broadcasts(db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    return {"templates": broadcast.TEMPLATES, "history": broadcast.history(db, em) if em else []}


@router.post("/api/ops/broadcasts/preview", dependencies=OFFICIAL)
def preview(body: BroadcastIn, db: Session = Depends(get_db)):
    return broadcast.preview(db, _em(db), body.target, body.text, **_kw(body))


@router.post("/api/ops/broadcasts", dependencies=OFFICIAL)
def send(body: BroadcastIn, db: Session = Depends(get_db)):
    b = broadcast.send(db, _em(db), body.target, body.text, body.level, **_kw(body))
    return {"id": b.id, "recipients": b.recipients, "sms": b.sms}


@router.post("/api/citizens/broadcasts/{bid}/seen")
def seen(bid: int, c: m.Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    if not broadcast.mark_seen(db, db.merge(c), bid):
        raise HTTPException(404)
    return {"ok": True}
