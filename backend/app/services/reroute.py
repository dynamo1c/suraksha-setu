"""Keep every household's walking route current, and tell them when it changes.

Called by engine.run_allocation after each (re)allocation. A unit gets a fresh route when:
  * it has no route yet (first assignment: no message, it is the first route);
  * its shelter changed (shelter closed / full / now unsafe / unreachable);
  * its current route crosses a road that has since been blocked or flooded.
For the last two a RouteChange row is logged, the assignment gets a phone notice, and
household members without a data connection get the same text by SMS (sms_outbox).
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Optional

from .geom import to_shape
from shapely.geometry import LineString, Polygon
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..core import roadblock as rb
from ..core import wire
from ..core.geo import LatLon, haversine_m
from . import live, routing
from .geom import to_latlon, to_ring

log = logging.getLogger(__name__)
WORKERS = 8
MOVED_M = 400            # re-plan a route whose start is this far from the household's position


def linestring_wkt(points: list[LatLon]) -> str:
    return "SRID=4326;LINESTRING(" + ", ".join(f"{lon} {lat}" for lat, lon in points) + ")"


def _block_shapes(blocks: list[m.RoadBlock]) -> list[tuple[m.RoadBlock, Polygon]]:
    return [(b, Polygon([(lon, lat) for lat, lon in to_ring(b.area)])) for b in blocks]


def _old_line(row: m.Assignment) -> Optional[LineString]:
    if row.route is None:
        return None
    try:
        return to_shape(row.route)
    except Exception:            # malformed / empty geometry from an older run
        return None


def refresh(db: Session, em: m.Emergency, rows: dict[str, m.Assignment], prev_shelter: dict[str, Optional[int]],
            unit_loc: dict[str, LatLon], unit_people: dict[str, list[int]], blocks: list[m.RoadBlock],
            blocked_rings: list[list[LatLon]], hazard_of_shelter: dict[int, float], now: datetime) -> dict:
    shapes = _block_shapes(blocks)
    shelters = {s.id: s for s in db.scalars(select(m.Shelter)).all()}
    todo = []
    for key, row in rows.items():
        before = prev_shelter.get(key)
        line = _old_line(row)
        hits = [b for b, poly in shapes if line is not None and line.intersects(poly)]
        if row.shelter_id is None:
            if before is not None:
                todo.append((key, row, before, line, hits))
            continue
        # The household is far from where its route starts (planned from the home pin, then the
        # phone's first fix came from elsewhere): plan it again from where they are, quietly.
        start = (line.coords[0][1], line.coords[0][0]) if line is not None and len(line.coords) else None
        moved = start is not None and key in unit_loc and haversine_m(start, unit_loc[key]) > MOVED_M
        if row.route is None or before != row.shelter_id or hits or moved:
            todo.append((key, row, before, line, hits))
    if not todo:
        return {"routes": 0, "changes": 0}

    def compute(item):
        key, row = item[0], item[1]
        if row.shelter_id is None or key not in unit_loc:
            return None
        return routing.route(unit_loc[key], to_latlon(shelters[row.shelter_id].location), blocked_rings, "foot")

    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(compute, todo))

    changes = 0
    citizens = {c.id: c for c in db.scalars(select(m.Citizen).where(
        m.Citizen.id.in_({cid for k, *_ in todo for cid in unit_people.get(k, [])}))).all()}
    for (key, row, before, line, hits), r in zip(todo, results):
        old_m = row.route_m
        if r is not None:
            row.route = linestring_wkt(r["points"]) if len(r["points"]) >= 2 else None
            row.route_m, row.route_s = r["distance_m"], r["time_s"]
            row.route_edges, row.route_streets = r.get("edges") or [], r.get("streets") or []
        else:
            row.route, row.route_m, row.route_s, row.route_edges, row.route_streets = None, None, None, [], []
        row.route_updated_at = now
        if before is None and row.shelter_id and row.shelter_id in shelters:
            # A first shelter: phones online get it on their next sync, those on SMS only would wait for
            # their next packet's reply (up to 30 min), so text it now.
            s = shelters[row.shelter_id]
            for cid in unit_people.get(key, []):
                c = citizens.get(cid)
                if c is None or (c.smartphone and c.last_via != "sms"):
                    continue
                if c.smartphone and row.route is not None:
                    db.add(m.SmsOutbox(at=now, phone=c.phone, citizen_id=cid, body=wire.route_sms(
                        row.shelter_id, row.route_m or 0, "new shelter", [[x, y] for x, y in to_shape(row.route).coords])))
                else:
                    km = f"{(row.route_m or 0) / 1000:.1f} km" if row.route_m else "nearby"
                    db.add(m.SmsOutbox(at=now, phone=c.phone, citizen_id=cid,
                                       body=f"SHELTER: {s.name}, {km}. Go now if safe. Reply HELP if trapped."[:320]))
            continue
        if before is None or (before == row.shelter_id and (line is None or not hits)):
            continue                                  # a new start point: nothing to announce

        # Why it changed, in words the household understands.
        block = hits[0] if hits else None
        if block is not None:
            reason = rb.block_reason(block.road_name, block.status, block.cause)
        elif before is not None and before != row.shelter_id:
            old = shelters.get(before)
            if (row.reason or "").startswith("moved: closer"):
                reason = "A closer shelter has opened"
            elif old is None or old.status == "closed":
                reason = f"{old.name if old else 'Your shelter'} is closed"
            elif hazard_of_shelter.get(before, 0) >= 0.4:
                reason = f"{old.name} is now inside a hazard zone"
            else:
                reason = f"{old.name} can no longer be reached safely or is full"
        else:
            reason = "Roads have changed"
        if row.shelter_id is None:
            kind = "no_route"
        elif before is not None and before != row.shelter_id:
            kind = "reassigned"
        else:
            kind = "reroute"
        new_name = shelters[row.shelter_id].name if row.shelter_id in shelters else None
        msg = rb.message(kind, reason, new_name, row.route_m, old_m)
        row.notice, row.notice_at = msg, now
        people = unit_people.get(key, [])
        db.add(m.RouteChange(emergency_id=em.id, unit_key=key, at=now, kind=kind, reason=reason[:240],
                             road_block_id=block.id if block else None, old_shelter_id=before,
                             new_shelter_id=row.shelter_id, old_m=old_m, new_m=row.route_m,
                             people=max(len(people), 1), message=msg))
        changes += 1
        # SMS for members who are on a feature phone or were last heard from by SMS (no data).
        for cid in people:
            c = citizens.get(cid)
            if c is not None and (not c.smartphone or _last_source(db, em, cid) == "sms"):
                db.add(m.SmsOutbox(at=now, phone=c.phone, body=msg[:320], citizen_id=cid))
                if c.smartphone and row.route is not None and row.shelter_id:
                    # Same news in Wire v1 for the app: shelter, distance and the new line in one SMS.
                    db.add(m.SmsOutbox(at=now, phone=c.phone, citizen_id=cid, body=wire.route_sms(
                        row.shelter_id, row.route_m or 0, wire_reason(kind, block),
                        [[x, y] for x, y in to_shape(row.route).coords])))
    if changes:
        live.publish("route_change", {"changes": changes})
    return {"routes": len(todo), "changes": changes}


def wire_reason(kind: str, block) -> str:
    if block is not None:
        return "road flooded" if block.status == "flooded" else "road blocked"
    return "new shelter" if kind == "reassigned" else "update"


def _last_source(db: Session, em: m.Emergency, cid: int) -> Optional[str]:
    return db.scalar(select(m.Ping.source).where(m.Ping.emergency_id == em.id, m.Ping.citizen_id == cid)
                     .order_by(m.Ping.sent_at.desc()).limit(1))
