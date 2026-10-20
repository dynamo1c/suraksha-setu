"""The live demo director (services/demo.py) and the warning stage (services/warning.py)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..services import demo, warning
from .common import OFFICIAL

router = APIRouter(tags=["demo"])


@router.get("/api/ops/warning")
async def get_warning():
    """Public like the map: the alert and the recommended boundary (nothing personal)."""
    def run():
        with SessionLocal() as db:
            return warning.warning(db)
    return await run_in_threadpool(run)


@router.get("/api/ops/boundary-suggest", dependencies=OFFICIAL)
async def boundary_suggest():
    def run():
        with SessionLocal() as db:
            r = warning.recommend(db)
            if r is None:
                raise HTTPException(404, "no area reaches HIGH in the next 36 h where people live")
            return r
    return await run_in_threadpool(run)


@router.get("/api/demo/status", dependencies=OFFICIAL)
def status(db: Session = Depends(get_db)):
    return demo.status(db)


def _run(fn):
    try:
        return fn()
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/api/demo/reset", dependencies=OFFICIAL)
async def reset():
    def run():
        with SessionLocal() as db:
            return demo.reset(db)
    return await run_in_threadpool(run)


@router.post("/api/demo/start-reporting", dependencies=OFFICIAL)
async def start_reporting():
    def run():
        with SessionLocal() as db:
            return _run(lambda: demo.start_reporting(db))
    return await run_in_threadpool(run)


@router.post("/api/demo/teams", dependencies=OFFICIAL)
def teams(db: Session = Depends(get_db)):
    return {"teams": demo.start_teams(db)}


@router.post("/api/demo/zones", dependencies=OFFICIAL)
def zones(db: Session = Depends(get_db)):
    return {"added": _run(lambda: demo.mark_zones(db))}


class WaveIn(BaseModel):
    n: int = Field(default=6, ge=1, le=40)


@router.post("/api/demo/sos-wave", dependencies=OFFICIAL)
def wave(body: WaveIn, db: Session = Depends(get_db)):
    return {"sos": _run(lambda: demo.sos_wave(db, body.n))}


@router.post("/api/demo/sms-burst", dependencies=OFFICIAL)
def sms_burst(db: Session = Depends(get_db)):
    return {"sms": _run(lambda: demo.sms_burst(db))}


class SkipIn(BaseModel):
    minutes: int = Field(ge=1, le=48 * 60)


@router.post("/api/demo/skip", dependencies=OFFICIAL)
def skip(body: SkipIn, db: Session = Depends(get_db)):
    return demo.skip(db, body.minutes)
