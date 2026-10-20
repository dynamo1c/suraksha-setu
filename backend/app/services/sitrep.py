"""Situation report: one page for the district collector (and the aftermath), plus CSV tables.

Who is accounted for (by PIN code area), shelters (occupancy, who is inside, supplies, staffing,
requests), rescue numbers, evacuation orders, roads, SMS, and the list of people not accounted for.
"""
from __future__ import annotations

import csv
import io
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from . import clock, dispatch, engine, evacuation, scenario, shelter_ops


def build(db: Session, em: m.Emergency) -> dict:
    now = clock.now()
    rec = engine.reconciliation(db, em)
    people, assess = engine.assessments_now(db, em)
    inside = engine.checked_in(db, em)
    cits = {c.id: c for c in db.scalars(select(m.Citizen)).all()}

    shelters = []
    for sh in db.scalars(select(m.Shelter).where(m.Shelter.status == "open").order_by(m.Shelter.name)).all():
        ids = [c for c, s in inside.items() if s == sh.id]
        ppl = [cits[i] for i in ids if i in cits]
        st = shelter_ops.staffing(db, em, sh) if ppl else None
        shelters.append({"id": sh.id, "name": sh.name.replace("DEMO ", ""), "kind": sh.kind, "capacity": sh.capacity,
                         "inside": len(ppl), "children": sum(1 for c in ppl if c.age is not None and c.age < 14),
                         "elderly": sum(c.elderly or 0 for c in ppl), "disabled": sum(c.disabled or 0 for c in ppl),
                         "pregnant": sum(c.pregnant or 0 for c in ppl),
                         "medical_notes": sum(1 for c in ppl if c.medical_notes),
                         "supplies": {k: v for k, v in (sh.supplies or {}).items() if k in ("food", "water", "medical", "power")},
                         "staffed_pct": st["staffed_pct"] if st else None, "open_requests": st["open_requests"] if st else 0})

    unacc = []
    for p in people:
        a = assess.get(p.id)
        if int(p.id) in inside or a is None or a.status not in ("UNKNOWN", "RESCUE", "WATCH"):
            continue
        c = cits.get(int(p.id))
        if c is None:
            continue
        unacc.append({"id": c.id, "name": c.name, "phone": c.phone, "pincode": c.home_pincode, "status": a.status,
                      "score": round(a.score), "last_seen": p.last_ping_at,
                      "lat": round(p.last_location[0], 3) if p.last_location else None,
                      "lon": round(p.last_location[1], 3) if p.last_location else None,
                      "reasons": "; ".join(a.reasons[:3])})
    unacc.sort(key=lambda x: -x["score"])

    orders = []
    for o in db.scalars(select(m.EvacOrder).where(m.EvacOrder.emergency_id == em.id).order_by(m.EvacOrder.issued_at)).all():
        orders.append({"zone": o.zone_name, "level": o.level, "status": o.status, "issued_at": o.issued_at,
                       "households": o.households, "people": o.people, **{k: v for k, v in evacuation.progress(db, o, now).items() if k != "late_list"}})

    sms = dict(db.execute(select(m.SmsOutbox.status, func.count()).group_by(m.SmsOutbox.status)).all())
    inbound = db.scalar(select(func.count(m.SmsLog.id)).where(m.SmsLog.at >= em.declared_at, m.SmsLog.at <= now))
    roads = dict(db.execute(select(m.RoadBlock.status, func.count()).where(m.RoadBlock.status != "cleared")
                            .group_by(m.RoadBlock.status)).all())
    reroutes = db.scalar(select(func.count(m.RouteChange.id)).where(m.RouteChange.emergency_id == em.id))
    return {
        "emergency": {"id": em.id, "name": em.name, "kind": em.kind, "declared_at": em.declared_at},
        "as_at": now, "mode": "replay" if scenario.region() else "live",
        "totals": {"people": rec.total, "households": rec.households, "outside_area": getattr(rec, "outside_area", 0), **rec.counts},
        "split_households": len(rec.split_groups),
        "by_area": [a.__dict__ for a in rec.by_area],
        "shelters": shelters,
        "shelter_totals": {k: sum(s[k] for s in shelters) for k in ("capacity", "inside", "children", "elderly", "disabled", "pregnant")},
        "rescue": dispatch.stats(db, em),
        "evacuation": orders,
        "roads": {"blocked_or_flooded": sum(v for k, v in roads.items() if k in ("blocked", "flooded")), "by_status": roads,
                  "households_rerouted": reroutes},
        "sms": {"inbound": inbound, "outbound": sms},
        "broadcasts": db.scalar(select(func.count(m.Broadcast.id)).where(m.Broadcast.emergency_id == em.id)),
        "unaccounted": unacc,
    }


def csv_table(report: dict, section: str) -> str:
    rows = {"areas": report["by_area"], "shelters": [{**s, "supplies": " ".join(f"{k}:{v}" for k, v in s["supplies"].items())}
                                                     for s in report["shelters"]],
            "unaccounted": report["unaccounted"]}.get(section)
    if rows is None:
        raise ValueError("section: areas | shelters | unaccounted")
    out = io.StringIO()
    if rows:
        w = csv.DictWriter(out, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow({k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()})
    return out.getvalue()
