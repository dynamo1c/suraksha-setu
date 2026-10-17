"""Safe routing via a self-hosted GraphHopper, with a straight-line fallback.

Blocked or flooded areas are sent with every request as a custom model, so
when an official marks a road blocked, the very next route avoids it. No
re-import of the map is needed.

If GraphHopper is not configured or not reachable, distances fall back to
straight-line x 1.3 so the rest of the system keeps working.
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Iterable, Optional, Sequence

import httpx

from ..config import settings
from ..core.allocator import straight_line_distance
from ..core.geo import LatLon, haversine_m, point_in_polygon

log = logging.getLogger(__name__)


def _custom_model(blocked: Sequence[list[LatLon]]) -> Optional[dict]:
    if not blocked:
        return None
    features = [{
        "type": "Feature", "id": f"b{i}", "properties": {},
        "geometry": {"type": "Polygon", "coordinates": [[[lon, lat] for lat, lon in ring]]},
    } for i, ring in enumerate(blocked)]
    return {
        "priority": [{"if": f"in_b{i}", "multiply_by": "0"} for i in range(len(blocked))],
        "areas": {"type": "FeatureCollection", "features": features},
    }


def crosses_blocked(a: LatLon, b: LatLon, blocked: Sequence[list[LatLon]], step_m: float = 25.0) -> bool:
    """Does the straight segment a->b pass through any blocked area? (sampled every `step_m`)"""
    if not blocked:
        return False
    n = max(int(haversine_m(a, b) / step_m), 1)
    for i in range(n + 1):
        t = i / n
        p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        if any(point_in_polygon(p, ring) for ring in blocked):
            return True
    return False


def _fallback(a: LatLon, b: LatLon, blocked: Sequence[list[LatLon]]) -> Optional[dict]:
    if crosses_blocked(a, b, blocked):
        return None
    d = straight_line_distance(a, b)
    return {"distance_m": d, "time_s": d / 1.2, "points": [a, b], "fallback": True}


_client: Optional[httpx.Client] = None
_down_until = 0.0            # circuit breaker: skip GraphHopper until this time (monotonic)
RETRY_AFTER_S = 30.0


def _http() -> httpx.Client:
    """One keep-alive connection pool for all route calls (allocation makes thousands)."""
    global _client
    if _client is None:
        _client = httpx.Client(base_url=settings.graphhopper_url, timeout=10)
    return _client


def route(a: LatLon, b: LatLon, blocked: Sequence[list[LatLon]] = (), profile: str = "foot",
          detail: bool = True) -> Optional[dict]:
    """Return {"distance_m", "time_s", "points": [(lat, lon), ...]} or None if no safe route.

    Tested against GraphHopper 11.1. A start point inside a blocked area is allowed (the
    person has to get out); a destination inside one is not. `detail=False` skips the
    route geometry and turn instructions (allocation only needs the distance).
    """
    if any(point_in_polygon(b, ring) for ring in blocked):
        return None                                  # the shelter itself is cut off
    global _down_until
    if not settings.graphhopper_url or time.monotonic() < _down_until:
        return _fallback(a, b, blocked)
    body = {
        "points": [[a[1], a[0]], [b[1], b[0]]],
        "profile": profile,
        "points_encoded": False,
        "instructions": detail,
        "calc_points": detail,
    }
    if detail:
        body["details"] = ["edge_id", "street_name"]
    cm = _custom_model(blocked)
    if cm:
        body["custom_model"] = cm
        body["ch.disable"] = True                    # GH: per-request custom models need the flexible mode
    try:
        r = _http().post("/route", json=body)
    except httpx.HTTPError as e:
        # A dead host costs seconds per call; one allocation makes thousands of calls.
        _down_until = time.monotonic() + RETRY_AFTER_S
        log.warning("GraphHopper unreachable (%s); straight-line fallback for %.0f s", e, RETRY_AFTER_S)
        return _fallback(a, b, blocked)
    if r.status_code != 200:
        err = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if any("ConnectionNotFound" in (h.get("details") or "") for h in err.get("hints", [])):
            return None                              # every road to the shelter is blocked
        log.warning("GraphHopper error %s (%s); using straight line", r.status_code, err.get("message"))
        return _fallback(a, b, blocked)
    path = r.json()["paths"][0]
    # GH snaps the shelter to the nearest usable road. If the last stretch from that road to
    # the shelter runs through a blocked area, the route only reaches the edge of the flood.
    snapped = path.get("snapped_waypoints", {}).get("coordinates") or []
    if snapped and crosses_blocked((snapped[-1][1], snapped[-1][0]), b, blocked):
        return None
    pts = [(lat, lon) for lon, lat in path["points"]["coordinates"]] if detail else [a, b]
    det = path.get("details", {})
    return {
        "distance_m": path["distance"],
        "time_s": path["time"] / 1000,
        "points": pts,
        "instructions": [{"text": i["text"], "distance_m": i["distance"]} for i in path.get("instructions", [])],
        # [[edge_id, first point index, last point index], ...] and [[street, metres], ...] along the route
        "edges": [[e[2], e[0], e[1]] for e in det.get("edge_id", [])],
        "streets": _streets(det.get("street_name", []), pts),
        "fallback": False,
    }


def _streets(intervals: list, pts: list) -> list:
    """Street names along the route with the metres on each (consecutive repeats merged)."""
    out: list = []
    for i0, i1, name in intervals:
        m = sum(haversine_m(pts[k], pts[k + 1]) for k in range(i0, min(i1, len(pts) - 1)))
        name = name or ""
        if out and out[-1][0] == name:
            out[-1][1] += m
        else:
            out.append([name, m])
    return [[n, round(m)] for n, m in out]


ROUTE_WORKERS = 8           # parallel GraphHopper requests during allocation
UNSAFE_CONSIDERED = 2       # shelters inside hazard zones routed per group, as a last resort


def make_distance_fn(shelter_locs: Sequence[LatLon], blocked: Sequence[list[LatLon]],
                     origins: Iterable[LatLon] = (), workers: int = ROUTE_WORKERS,
                     unsafe: Iterable[LatLon] = ()):
    """Distance function for the allocator.

    Only the nearest N shelters (straight line) are routed for each group; the
    rest count as unreachable. That keeps a 1,500-group allocation to a few
    thousand route calls instead of 60,000. Shelters in `unsafe` (inside a
    HIGH/SEVERE hazard zone) do not use up those N places: the N nearest safe
    shelters are always candidates, plus the nearest 2 unsafe ones as a last resort.

    Every (origin, nearby shelter) pair is routed up front, `workers` requests at a
    time, and the allocator then only reads the finished table. The allocator itself
    stays single-threaded, so the result is exactly the same as one call at a time.
    """
    n = settings.shelters_considered
    bad = set(unsafe)
    shelters = list(dict.fromkeys(shelter_locs))
    safe_l = [s for s in shelters if s not in bad]
    unsafe_l = [s for s in shelters if s in bad]
    blocked_l = [list(r) for r in blocked]
    nearest: dict[LatLon, frozenset] = {}
    table: dict[tuple[LatLon, LatLon], Optional[float]] = {}

    def near(a: LatLon) -> frozenset:
        if a not in nearest:
            key = lambda s: (haversine_m(a, s), s)  # noqa: E731
            nearest[a] = frozenset(sorted(safe_l, key=key)[:n] + sorted(unsafe_l, key=key)[:UNSAFE_CONSIDERED])
        return nearest[a]

    def one(pair: tuple[LatLon, LatLon]) -> Optional[float]:
        r = route(pair[0], pair[1], blocked_l, detail=False)
        return None if r is None else r["distance_m"]

    pairs = [(a, b) for a in dict.fromkeys(origins) for b in sorted(near(a))]
    if pairs:
        with ThreadPoolExecutor(max_workers=max(workers, 1)) as pool:
            table.update(zip(pairs, pool.map(one, pairs)))

    def dist(a: LatLon, b: LatLon) -> Optional[float]:
        if b not in near(a):
            return None
        if (a, b) not in table:              # an origin that was not pre-routed
            table[(a, b)] = one((a, b))
        return table[(a, b)]

    return dist
