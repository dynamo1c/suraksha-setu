"""Road-exact blocking and the "your route changed" messages (pure Python).

An official clicks a road on the map: the dashboard sends that road stretch (the
GraphHopper edge between two junctions, or a longer stretch between two clicks along the
same road). Routing must then avoid exactly that stretch and nothing else:

  * the block is a narrow strip, `half_width_m` either side of the centre line, so a
    parallel road 20 m away stays open;
  * both ends are trimmed back by `trim_m`, so the roads crossing at the junctions at
    each end stay open too (only the blocked stretch itself is avoided).

GraphHopper avoids every edge whose geometry touches a blocked polygon, which is why
the trimming matters.
"""
from __future__ import annotations

from typing import Optional, Sequence

from .geo import LatLon, haversine_m
from .road_risk import buffer_line

HALF_WIDTH_M = 6.0
TRIM_M = 8.0

CAUSES = {
    "flooding": "flooded",
    "landslide": "blocked by a landslide",
    "tree_fall": "blocked by fallen trees",
    "bridge_down": "closed: bridge damaged",
    "debris": "blocked by debris",
    "accident": "blocked by an accident",
    "other": "closed",
}
STATUS_TEXT = {"flooded": "flooded", "blocked": "blocked", "risky": "risky"}


def length_m(points: Sequence[LatLon]) -> float:
    return sum(haversine_m(a, b) for a, b in zip(points, points[1:]))


def _cut(points: Sequence[LatLon], from_start_m: float) -> list[LatLon]:
    """Drop the first `from_start_m` metres of a polyline (interpolating the new first point)."""
    left = from_start_m
    for i, (a, b) in enumerate(zip(points, points[1:])):
        d = haversine_m(a, b)
        if d >= left:
            t = left / d if d else 0.0
            p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            return [p, *points[i + 1:]]
        left -= d
    return [points[-1]]


def trim_line(points: Sequence[LatLon], trim_m: float = TRIM_M) -> list[LatLon]:
    """Shorten both ends by `trim_m`; very short stretches keep at least their middle third."""
    pts = [tuple(p) for p in points]
    if len(pts) < 2:
        return pts
    total = length_m(pts)
    t = min(trim_m, total / 3)
    pts = _cut(pts, t)
    pts = list(reversed(_cut(list(reversed(pts)), t)))
    return pts if len(pts) >= 2 else [tuple(points[0]), tuple(points[-1])]


def block_polygon(points: Sequence[LatLon], half_width_m: float = HALF_WIDTH_M, trim_m: float = TRIM_M) -> list[LatLon]:
    """Closed (lat, lon) ring around the trimmed road stretch."""
    return buffer_line(trim_line(points, trim_m), half_width_m)


def block_reason(road_name: Optional[str], status: str, cause: Optional[str]) -> str:
    road = (road_name or "").strip() or "A road on your route"
    what = CAUSES.get(cause or "", STATUS_TEXT.get(status, "blocked"))
    return f"{road} is {what}"


def km(m: Optional[float]) -> str:
    if m is None:
        return "?"
    return f"{m / 1000:.1f} km" if m >= 1000 else f"{round(m / 10) * 10:.0f} m"


def message(kind: str, reason: str, shelter: Optional[str], new_m: Optional[float], old_m: Optional[float]) -> str:
    """Short text for the phone and for SMS (kept under ~160 characters where possible)."""
    if kind == "no_route":
        return f"NO SAFE ROUTE: {reason}. Stay on high ground, press HELP in the app or SMS HELP, or dial 112."
    if kind == "reassigned":
        return f"SHELTER CHANGED: {reason}. Go to {shelter}, {km(new_m)}. Open the app for the route."
    extra = ""
    if new_m is not None and old_m is not None and abs(new_m - old_m) >= 50:
        extra = f" ({'+' if new_m > old_m else '-'}{km(abs(new_m - old_m))})"
    return f"ROUTE CHANGED: {reason}. New route to {shelter}: {km(new_m)}{extra}."


def main_street(streets: Sequence[Sequence], skip_unnamed: bool = True) -> Optional[str]:
    """The street a route or stretch mostly runs on."""
    named = [(n, m) for n, m in streets if n or not skip_unnamed]
    return max(named, key=lambda x: x[1])[0] if named else None

