"""Whose phone should look again after a change (services/live.py calls `resolve` on every publish).

A waiting long-poll (/api/citizens/sync?wait=) recomputes the phone's state when something that could
change it happened. City-wide changes (an emergency declared, an allocation, a road or hazard, a
broadcast, the clock) concern every phone: `None`. A personal change concerns a few: an SOS, a SAFE or
a check-in (the person and their household, whose family list shows it), a rescue task or message (its
people), a team (the people it is going to). Before this, every SOS anywhere woke every waiting phone
(48 % of the API's CPU with 100 phones, scripts/stress_test.py, 20 Oct).
"""
from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy import select

from .. import models as m
from ..core import rescue as rr

log = logging.getLogger(__name__)
NOBODY: set[int] = set()
# Nothing a phone's state shows, or it shows only through what follows: a road block, a hazard zone or a
# closed shelter changes a phone only if its route or shelter changes, and the allocation that follows
# wakes exactly those households (engine.run_allocation -> "woken").
QUIET = {"report", "sms_out", "team_alert", "callback", "team_pos", "road", "hazard", "shelter", "sensor",
         "allocation", "route_change"}


def _household(db, cid: Optional[int]) -> set[int]:
    if cid is None:
        return set()
    gid = db.scalar(select(m.Citizen.group_id).where(m.Citizen.id == cid))
    if gid is None:
        return {cid}
    return set(db.scalars(select(m.Citizen.id).where(m.Citizen.group_id == gid)).all()) | {cid}


def _task_people(db, tid) -> set[int]:
    t = db.get(m.RescueTask, tid) if tid else None
    return set(t.citizen_ids or []) if t else set()


def _team_people(db, team_id) -> set[int]:
    out: set[int] = set()
    for ids in db.scalars(select(m.RescueTask.citizen_ids).where(m.RescueTask.team_id == team_id,
                                                                m.RescueTask.status.in_(rr.ACTIVE))).all():
        out.update(ids or [])
    return out


def resolve(event: str, data: dict) -> Optional[set[int]]:
    """The citizens concerned, or None = everyone."""
    if event in QUIET:
        return NOBODY
    if event not in {"sos", "safe", "checkin", "rescue_task", "message", "team", "rescue", "family"}:
        return None
    from ..db import SessionLocal
    try:
        with SessionLocal() as db:
            if event in ("sos", "safe"):
                return _household(db, data.get("citizen_id"))
            if event == "checkin":
                if "citizen_id" in data:
                    return _household(db, data["citizen_id"])
                if "task_id" in data:
                    return _task_people(db, data["task_id"])
                return None                                  # a desk check-in of a whole group
            if event == "rescue_task":
                return _task_people(db, data.get("id"))
            if event == "message":
                return _task_people(db, data["task_id"]) if data.get("task_id") else NOBODY
            if event == "team":
                return _team_people(db, data["id"]) if data.get("id") else NOBODY
            if event == "family":
                gid = data.get("group_id")
                return set(db.scalars(select(m.Citizen.id).where(m.Citizen.group_id == gid)).all()) if gid else NOBODY
            if event == "rescue":                            # a detector run: the people in any active task
                out: set[int] = set()
                em = db.scalars(select(m.Emergency.id).where(m.Emergency.active.is_(True))).first()
                for ids in db.scalars(select(m.RescueTask.citizen_ids).where(
                        m.RescueTask.emergency_id == em, m.RescueTask.status.in_(rr.ACTIVE))).all():
                    out.update(ids or [])
                return out
    except Exception:                                        # never let a wake lookup break the write
        log.exception("wake lookup failed for %s", event)
    return None
