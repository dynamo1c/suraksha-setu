"""Shared helpers for routers."""
from __future__ import annotations

import logging

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..db import SessionLocal, get_db
from ..services import engine, live

log = logging.getLogger(__name__)

EMERGENCY_CONTACTS = [
    {"name": "Emergency (all services)", "number": "112"},
    {"name": "Ambulance", "number": "108"},
    {"name": "Fire & Rescue", "number": "101"},
    {"name": "State Disaster Control Room", "number": "1070"},
    {"name": "District Disaster Control Room", "number": "1077"},
]


def current_citizen(x_citizen_token: str = Header(...), db: Session = Depends(get_db)) -> m.Citizen:
    c = db.scalars(select(m.Citizen).where(m.Citizen.token == x_citizen_token)).first()
    if not c:
        raise HTTPException(401, "unknown device token")
    return c


def rebalance_in_background(reason: str) -> None:
    """Re-run allocation after a change. Runs off the request so the dashboard stays snappy."""
    db = SessionLocal()
    try:
        em = engine.active_emergency(db)
        if not em:
            return
        summary = engine.run_allocation(db, em)
        summary["reason"] = reason
        live.publish("allocation", summary)
    except Exception:
        log.exception("rebalance failed")
    finally:
        db.close()


def detect_in_background() -> None:
    """Re-run the stranded detector now (e.g. after the replay clock jumps)."""
    db = SessionLocal()
    try:
        em = engine.active_emergency(db)
        if em:
            live.publish("rescue", engine.run_detector(db, em))
    except Exception:
        log.exception("detector run failed")
    finally:
        db.close()
