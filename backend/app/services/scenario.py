"""Which mode the command center is in: the live All-India monitor or one past disaster.

Switching never deletes anything. Every archive scenario has its own Emergency row (tagged
with the scenario id), and citizens' pings, check-ins, assignments and rescue tasks all hang
off that emergency. Switching only flips which emergency is active and moves the replay
clock, so Michaung's 200 simulated citizens and their rescue tasks are exactly as they were
when you come back. Each scenario's replay time is remembered separately.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import demo_specs as ds
from ..core import scenarios as sc
from . import clock
from .geom import polygon_wkt

STATE_KEY = "scenario"
_current = "live"


def set_current(sid) -> None:
    """Another API process switched the mode (services/live.py)."""
    global _current
    if sid in sc.BY_ID:
        _current = sid


def current() -> str:
    return _current


def region() -> Optional[str]:
    """Which archive data (weather_points.region etc.) the data endpoints show; None in live mode."""
    return None if _current == "live" else _current


def _state(db: Session) -> dict:
    row = db.get(m.AppState, STATE_KEY)
    return dict(row.value) if row and row.value else {"current": _current, "clocks": {}, "live_emergency": None}


def _save(db: Session, st: dict) -> None:
    row = db.get(m.AppState, STATE_KEY) or m.AppState(key=STATE_KEY)
    row.value = st
    db.add(row)


def _save_clock_row(db: Session) -> None:
    row = db.get(m.AppState, "clock") or m.AppState(key="clock")
    row.value = clock.state()
    db.add(row)


def load(db: Session) -> None:
    """At startup: restore the mode; an older database starts in the mode of its active emergency."""
    global _current
    row = db.get(m.AppState, STATE_KEY)
    if row and row.value and row.value.get("current") in sc.BY_ID:
        _current = row.value["current"]
        return
    em = db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True)).order_by(m.Emergency.declared_at.desc())).first()
    _current = em.scenario if em is not None and em.scenario in sc.BY_ID else "live"
    _save(db, {"current": _current, "clocks": {}, "live_emergency": None})
    db.commit()


def _remember_clock(st: dict) -> None:
    if _current != "live":
        st["clocks"][_current] = {"at": clock.now().isoformat(), "speed": clock.status()["speed"]}


def enter_for_declare(db: Session, sid: str) -> None:
    """POST /api/emergencies with an explicit scenario: make it current (clock of the old one saved)."""
    global _current
    if sid not in sc.BY_ID or sid == _current:
        return
    st = _state(db)
    _remember_clock(st)
    _current = st["current"] = sid
    _save(db, st)


def enter_without_emergency(db: Session, sid: str, at: datetime) -> None:
    """Make a replay current at `at` with no emergency active (services/demo.py: the warning stage,
    before the official declares)."""
    global _current
    st = _state(db)
    _remember_clock(st)
    for em in db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True))).all():
        em.active = False
    clock.set_simulated(at, 1.0)
    _current = st["current"] = sid
    st["clocks"][sid] = {"at": at.isoformat(), "speed": 1.0}
    _save(db, st)
    _save_clock_row(db)


def scenario_emergency(db: Session, sid: str) -> Optional[m.Emergency]:
    return db.scalars(select(m.Emergency).where(m.Emergency.scenario == sid)
                      .order_by(m.Emergency.declared_at.desc(), m.Emergency.id.desc())).first()


def _create_archive_emergency(db: Session, s: sc.Scenario) -> m.Emergency:
    declared = datetime.fromisoformat(s.declared_at.replace("Z", "+00:00"))
    em = m.Emergency(name=f"{s.name} ({s.when}, archive replay)", kind=s.kind if s.kind != "landslide" else "flood",
                     scenario=s.id, zone=polygon_wkt(list(s.zone)), declared_at=declared, active=False)
    db.add(em)
    db.flush()
    for h in s.hazards:
        db.add(m.HazardZone(emergency_id=em.id, name=h.name, kind=h.kind, severity=h.severity,
                            area=polygon_wkt(h.polygon), source="official", updated_at=declared))
    return em


def select_scenario(db: Session, sid: str) -> dict:
    global _current
    s = sc.BY_ID.get(sid)
    if s is None:
        raise HTTPException(404, "unknown scenario")
    st = _state(db)
    target_em = None
    _remember_clock(st)
    leaving = None                             # a live emergency this switch turns off
    if _current == "live":
        live_em = db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True))).first()
        st["live_emergency"] = live_em.id if live_em is not None else None
        if sid != "live":
            leaving = live_em

    def told(r: dict) -> dict:
        # Phones that only hear SMS would stay in emergency mode: tell them it is off (after any demo
        # reset, which expires queued texts).
        if leaving is not None:
            from .citizen_info import queue_end_sms
            queue_end_sms(db, leaving)
            db.commit()
        return r
    if sid in ds.SPECS:
        # Every past disaster is a live demo (services/demo.py). Its simulated world not loaded: open it
        # fresh at its warning stage. Loaded but nothing declared yet: back to that warning stage.
        from . import demo
        if demo.loaded(db) != sid:
            _save(db, st)
            r = demo.reset(db, sid)
            return told({"current": sid, "clock": r["clock"], "emergency_id": None})
        target_em = db.scalars(select(m.Emergency).where(m.Emergency.scenario == sid, m.Emergency.ended_at.is_(None))
                               .order_by(m.Emergency.declared_at.desc())).first()
        if target_em is None:
            _save(db, st)
            saved = st["clocks"].get(sid)
            at = datetime.fromisoformat(saved["at"].replace("Z", "+00:00")) if saved else ds.SPECS[sid].warning_at
            enter_without_emergency(db, sid, at)
            db.commit()
            return told({"current": sid, "clock": clock.status(), "emergency_id": None})
    elif sid != "live":
        target_em = scenario_emergency(db, sid)
        if target_em is None and not s.hazards:
            raise HTTPException(409, f"{s.short} is not seeded yet: run scripts/seed_demo.py")

    for em in db.scalars(select(m.Emergency).where(m.Emergency.active.is_(True))).all():
        em.active = False                      # paused, not ended: no ended_at
    if sid == "live":
        clock.reset()
        em = db.get(m.Emergency, st.get("live_emergency")) if st.get("live_emergency") else None
        if em is not None and em.ended_at is None:
            em.active = True
            if _current != "live":             # back on after a replay: SMS-only phones get the alert again
                from .citizen_info import queue_emergency_sms
                queue_emergency_sms(db, em)
    else:
        if target_em is None:
            target_em = _create_archive_emergency(db, s)
        target_em.active, target_em.ended_at = True, None
        # A replay always runs with its area's official shelters open (a live emergency that ended
        # nearby may have put them back to standby).
        from . import scope
        for sh in db.scalars(select(m.Shelter).where(m.Shelter.kind == "official", m.Shelter.status == "standby",
                                                     scope.within(m.Shelter.location, target_em))).all():
            sh.status = "open"
        saved = st["clocks"].get(sid)
        at = saved["at"] if saved else s.default_at
        clock.set_simulated(datetime.fromisoformat(at.replace("Z", "+00:00")), saved["speed"] if saved else 1.0)
    _current = st["current"] = sid
    _save(db, st)
    _save_clock_row(db)
    db.commit()
    return told({"current": sid, "clock": clock.status(), "emergency_id": target_em.id if target_em else st.get("live_emergency")})
