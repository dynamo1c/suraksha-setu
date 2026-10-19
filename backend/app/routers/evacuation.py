"""Evacuation before the flood: outlook per area, orders, progress (services/evacuation.py)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..db import SessionLocal, get_db
from ..services import engine, evacuation, live
from .common import OFFICIAL

router = APIRouter(prefix="/api/ops/evacuation", tags=["evacuation"])


class OrderIn(BaseModel):
    zone_id: int = Field(ge=0)                     # 0 = the whole emergency area
    level: str = Field(pattern="^(WARNING|EVACUATE)$")


@router.get("", dependencies=OFFICIAL)
async def outlook():
    """Per hazard zone: forecast level (EVACUATE / WARNING / WATCH / NONE), when it gets dangerous and
    why, who lives there, the earliest leave-by; plus every order with its progress."""
    def run():
        with SessionLocal() as db:
            em = engine.active_emergency(db)
            return evacuation.overview(db, em) if em else {"zones": [], "orders": []}
    return await run_in_threadpool(run)


@router.post("/orders", dependencies=OFFICIAL)
def issue(body: OrderIn, db: Session = Depends(get_db)):
    em = engine.active_emergency(db)
    if em is None:
        raise HTTPException(409, "no active emergency")
    if not any(a["id"] == body.zone_id for a in evacuation.areas(db, em)):
        raise HTTPException(404, "no such zone in this emergency")
    for old in db.scalars(select(m.EvacOrder).where(m.EvacOrder.emergency_id == em.id, m.EvacOrder.status == "active",
                                                    m.EvacOrder.hazard_zone_id == (body.zone_id or None))).all():
        old.status = "replaced"                     # a WARNING upgraded to EVACUATE replaces it
    o = evacuation.issue(db, em, body.zone_id, body.level)
    return {"id": o.id, "households": o.households, "people": o.people, "progress": evacuation.progress(db, o)}


@router.post("/orders/{oid}/cancel", dependencies=OFFICIAL)
def cancel(oid: int, db: Session = Depends(get_db)):
    o = db.get(m.EvacOrder, oid)
    if o is None:
        raise HTTPException(404)
    o.status = "cancelled"
    db.commit()
    live.publish("evacuation", {"order": oid, "cancelled": True})
    return {"ok": True}


@router.post("/orders/{oid}/follow-up", dependencies=OFFICIAL)
def follow_up(oid: int, db: Session = Depends(get_db)):
    o = db.get(m.EvacOrder, oid)
    if o is None:
        raise HTTPException(404)
    return {"tasks": evacuation.follow_up(db, o)}
