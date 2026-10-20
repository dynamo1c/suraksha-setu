"""Privacy by design, enforced: location data is deleted a fixed time after a real emergency ends.

What is stored at all (already enforced elsewhere): fixes only during a declared emergency and
only inside its area (services/uplink.py drops the rest).

What this module deletes when the retention time is over (default 30 days after the end, so the
after-disaster reconciliation still has it):
  - every location fix of the emergency (pings) and the hazard-zone stays (hazard_presence),
  - the Wire packets in the SMS log (their bodies carry encoded positions),
  - walking routes of the households (they start at a person's position),
  - team phones' last positions,
and it coarsens what has to stay for the aftermath: rescue task points are rounded to ~1 km and
citizen reports lose the reporter (the hazard point itself is public-safety data and is kept).

Before deleting, anonymous counts are kept: people per ~1 km cell per hour (location_stats).
Archive replays (scenario != live) hold simulated people only and are never purged by the timer.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from .. import models as m
from ..config import settings
from . import live

log = logging.getLogger(__name__)

CELL_DEG = 0.01                       # ~1.1 km


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def retention_days() -> int:
    return int(getattr(settings, "location_retention_days", 30) or 30)


def is_real(em: m.Emergency) -> bool:
    """A declared (live) emergency, not one of the archive replays with simulated citizens."""
    return em.scenario in (None, "", "live")


def schedule(em: m.Emergency) -> None:
    """Called when an emergency ends: start the countdown (real time, not the replay clock)."""
    if is_real(em) and em.purged_at is None:
        em.purge_at = utcnow() + timedelta(days=retention_days())


def stored(db: Session, em: m.Emergency) -> dict:
    fixes, people, first, last = db.execute(
        select(func.count(m.Ping.id), func.count(func.distinct(m.Ping.citizen_id)), func.min(m.Ping.sent_at),
               func.max(m.Ping.sent_at)).where(m.Ping.emergency_id == em.id)).one()
    stays = db.scalar(select(func.count(m.HazardPresence.id)).where(m.HazardPresence.emergency_id == em.id))
    routes = db.scalar(select(func.count(m.Assignment.id)).where(m.Assignment.emergency_id == em.id,
                                                                 m.Assignment.route.is_not(None)))
    stats = db.scalar(select(func.count(m.LocationStat.id)).where(m.LocationStat.emergency_id == em.id))
    return {"fixes": fixes, "people": people, "first_fix": first, "last_fix": last, "zone_stays": stays,
            "routes": routes, "anonymous_cells": stats}


def _aggregate(db: Session, em: m.Emergency) -> int:
    """Anonymous counts that survive the purge: distinct people per ~1 km cell per hour."""
    db.execute(delete(m.LocationStat).where(m.LocationStat.emergency_id == em.id))
    rows = db.execute(text("""
        SELECT date_trunc('hour', sent_at) AS hour,
               round(ST_Y(location) / :c) * :c AS lat, round(ST_X(location) / :c) * :c AS lon,
               count(DISTINCT citizen_id) AS people
        FROM pings WHERE emergency_id = :e AND location IS NOT NULL
        GROUP BY 1, 2, 3"""), {"c": CELL_DEG, "e": em.id}).all()
    for hour, lat, lon, people in rows:
        db.add(m.LocationStat(emergency_id=em.id, hour=hour, lat=float(lat), lon=float(lon), people=int(people)))
    return len(rows)


def purge(db: Session, em: m.Emergency, reason: str = "retention") -> dict:
    """Delete the emergency's location data now (keeps anonymous counts). Returns what was removed."""
    before = stored(db, em)
    cells = _aggregate(db, em)
    fixes = db.execute(delete(m.Ping).where(m.Ping.emergency_id == em.id)).rowcount
    stays = db.execute(delete(m.HazardPresence).where(m.HazardPresence.emergency_id == em.id)).rowcount
    routes = db.execute(update(m.Assignment).where(m.Assignment.emergency_id == em.id)
                        .values(route=None, route_edges=None, route_streets=None)).rowcount
    # rescue task points: rounded to the ~1 km cell (who was in it stays, for the reconciliation)
    db.execute(text("""UPDATE rescue_tasks SET location = ST_SetSRID(ST_MakePoint(
                         round(ST_X(location) / :c) * :c, round(ST_Y(location) / :c) * :c), 4326)
                       WHERE emergency_id = :e AND location IS NOT NULL"""), {"c": CELL_DEG, "e": em.id})
    db.execute(update(m.CitizenReport).where(m.CitizenReport.emergency_id == em.id).values(citizen_id=None))
    end = em.ended_at or utcnow()
    sms = db.execute(update(m.SmsLog).where(m.SmsLog.kind.in_(("WIRE", "BADWIRE", "TEAM")),
                                            m.SmsLog.at >= em.declared_at, m.SmsLog.at <= end)
                     .values(body="[location data deleted]")).rowcount
    db.execute(update(m.TeamMember).where(m.TeamMember.last_fix_at >= em.declared_at, m.TeamMember.last_fix_at <= end)
               .values(last_lat=None, last_lon=None, last_fix_at=None))
    em.purged_at = utcnow()
    em.purge_reason = reason[:40]
    db.commit()
    live.publish("privacy", {"emergency": em.id})
    out = {"fixes": fixes, "people": before["people"], "zone_stays": stays, "routes": routes, "sms_packets": sms,
           "anonymous_cells_kept": cells}
    log.info("location data of emergency %s deleted (%s): %s", em.id, reason, out)
    return out


def purge_due(db: Session) -> list[int]:
    """Run from a background loop: purge every ended emergency whose time is up."""
    done = []
    for em in db.scalars(select(m.Emergency).where(m.Emergency.active.is_(False), m.Emergency.purge_at.is_not(None),
                                                   m.Emergency.purge_at <= utcnow(), m.Emergency.purged_at.is_(None))).all():
        purge(db, em)
        done.append(em.id)
    return done


def overview(db: Session) -> dict:
    ems = db.scalars(select(m.Emergency).order_by(m.Emergency.id.desc())).all()
    out = []
    for em in ems:
        s = stored(db, em)
        if not (em.active or s["fixes"] or em.purged_at or em.purge_at):
            continue
        out.append({"id": em.id, "name": em.name, "active": em.active, "real": is_real(em), "scenario": em.scenario,
                    "declared_at": em.declared_at, "ended_at": em.ended_at, "purge_at": em.purge_at,
                    "purged_at": em.purged_at, **s})
    return {"retention_days": retention_days(), "emergencies": out,
            "rules": [
                "Locations are stored only while an emergency is declared, and only inside its area (+3 km).",
                f"{retention_days()} days after a declared emergency ends, every stored location is deleted automatically.",
                "Before deletion, only anonymous counts are kept: people per ~1 km area per hour.",
                "Elderly / disabled / pregnant counts are used for supplies and care, never for shelter allocation.",
                "A person can delete all their data from the app at any time (Settings → Delete my data).",
                "Archive replays (e.g. Cyclone Michaung) contain simulated people only.",
            ]}


def delete_citizen(db: Session, c: m.Citizen) -> dict:
    """Right to erasure: the person and everything about them. Rescue history keeps only a gap."""
    cid = c.id
    # Lock the person first: a packet arriving from the phone at this moment would otherwise add a
    # fix after the fixes were deleted and the delete would fail on it (scripts/stress_test.py).
    db.execute(select(m.Citizen.id).where(m.Citizen.id == cid).with_for_update())
    out = {
        "fixes": db.execute(delete(m.Ping).where(m.Ping.citizen_id == cid)).rowcount,
        "zone_stays": db.execute(delete(m.HazardPresence).where(m.HazardPresence.citizen_id == cid)).rowcount,
        "checkins": db.execute(delete(m.CheckIn).where(m.CheckIn.citizen_id == cid)).rowcount,
    }
    db.execute(delete(m.Assignment).where(m.Assignment.unit_key == f"c:{cid}"))
    db.execute(update(m.CitizenReport).where(m.CitizenReport.citizen_id == cid).values(citizen_id=None))
    db.execute(update(m.SmsLog).where(m.SmsLog.citizen_id == cid).values(citizen_id=None, body="[deleted]", phone="deleted"))
    db.execute(update(m.SmsOutbox).where(m.SmsOutbox.citizen_id == cid, m.SmsOutbox.status.in_(("queued", "sending")))
               .values(status="expired"))
    db.execute(update(m.SmsOutbox).where(m.SmsOutbox.citizen_id == cid).values(citizen_id=None, phone="deleted"))
    db.execute(update(m.Message).where(m.Message.sender == "citizen", m.Message.sender_id == cid)
               .values(sender_name="(deleted)", sender_id=None))
    for t in db.scalars(select(m.RescueTask).where(text("rescue_tasks.citizen_ids::jsonb @> to_jsonb(:cid)")
                                                    .bindparams(cid=cid))).all():
        t.citizen_ids = [x for x in t.citizen_ids if x != cid]
    for extra in ("citizen_skills", "role_assignments", "shelter_requests", "checkouts"):
        if db.scalar(text("SELECT to_regclass(:t)"), {"t": extra}) is not None:
            db.execute(text(f"DELETE FROM {extra} WHERE citizen_id = :c"), {"c": cid})
    db.execute(update(m.Citizen).where(m.Citizen.added_by == cid).values(added_by=None))
    db.delete(c)
    db.commit()
    return out


def citizen_data(db: Session, c: m.Citizen) -> dict:
    """What the server holds about this person (shown in the app)."""
    fixes, first, last = db.execute(select(func.count(m.Ping.id), func.min(m.Ping.sent_at), func.max(m.Ping.sent_at))
                                    .where(m.Ping.citizen_id == c.id)).one()
    return {
        "profile": {k: getattr(c, k) for k in ("name", "phone", "age", "gender", "blood_group", "medical_notes", "address",
                                               "emergency_contact_name", "emergency_contact_phone", "home_pincode")
                    if getattr(c, k) not in (None, "")},
        "home_pin": c.home_lat is not None, "consent_at": c.consent_at,
        "locations": {"count": fixes, "first": first, "last": last},
        "checkins": db.scalar(select(func.count(m.CheckIn.id)).where(m.CheckIn.citizen_id == c.id)),
        "reports": db.scalar(select(func.count(m.CitizenReport.id)).where(m.CitizenReport.citizen_id == c.id)),
        "retention_days": retention_days(),
    }
