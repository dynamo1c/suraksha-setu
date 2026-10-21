"""Recommend an emergency boundary from the forecast (no DB): where will it be dangerous, and where
do people live?

1. Every weather point gets its forecast peak severity for the next 36 h (core/evacuation.project:
   the same explainable severity model, run on the forecast rain, gusts and river flow).
2. The peaks are spread onto a fine grid (~1 km, inverse-distance weighting between the points).
3. Cells at HIGH or above (>= 0.4) are kept, but only where people live (within ~1.5 km of a
   registered home or a shelter): sea and empty land drop out. Inside known hazard-prone areas (places
   that flooded / slid before) a lower forecast is enough (PRONE_FACTOR x the threshold): the coarse
   weather model cannot see a steep valley or a river bank.
4. The kept cells are merged into one smoothed polygon: the part holding the most registered people.

The official always reviews it: it is drawn as an editable boundary, never declared by itself.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

from shapely.geometry import MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union

THRESHOLD = 0.4
PRONE_FACTOR = 0.7
CELL_DEG = 0.01
POPULATED_DEG = 0.0135          # ~1.5 km


@dataclass(frozen=True)
class PointRisk:
    lat: float
    lon: float
    peak: float                 # 0..1 forecast peak severity
    reasons: tuple[str, ...] = ()


@dataclass
class Recommendation:
    ring: list[tuple[float, float]]          # (lat, lon) corners, closed implicitly
    area_km2: float
    cells: int
    peak: float
    people: int                              # registered people inside
    shelters: int
    reasons: list[str] = field(default_factory=list)


def _idw(lat: float, lon: float, pts: Sequence[PointRisk]) -> float:
    num = den = 0.0
    for p in pts:
        d2 = (p.lat - lat) ** 2 + (p.lon - lon) ** 2
        if d2 < 1e-10:
            return p.peak
        w = 1 / d2
        num += w * p.peak
        den += w
    return num / den if den else 0.0


def recommend(pts: Sequence[PointRisk], homes: Sequence[tuple[float, float]], shelters: Sequence[tuple[float, float]],
              bbox: tuple[float, float, float, float], threshold: float = THRESHOLD,
              prone: Sequence[Polygon] = (), merge: bool = False,
              min_shelters: int = 0) -> Optional[Recommendation]:
    """bbox = (south, west, north, east). None when nothing reaches the threshold where people live.
    `prone`: known hazard-prone areas (lon/lat polygons), kept from PRONE_FACTOR x the threshold.
    `merge`: a disaster spread along a coast: one boundary around every danger part with people in it.
    `min_shelters`: grow the boundary to take in the nearest official shelters (people need somewhere to go)."""
    if not pts:
        return None
    s, w, n, e = bbox
    populated = unary_union([Point(lo, la).buffer(POPULATED_DEG) for la, lo in list(homes) + list(shelters)]) \
        if (homes or shelters) else box(w, s, e, n)
    prone_area = unary_union(list(prone)) if prone else None
    if prone_area is not None:
        # the forecast grid is coarse: only look where something can happen (prone areas + populated land)
        pw, ps, pe, pn = prone_area.buffer(0.03).bounds
        s, w, n, e = max(s, ps), max(w, pw), min(n, pn), min(e, pe)
    cells = []
    lat = s
    while lat < n:
        lon = w
        while lon < e:
            c = (lat + CELL_DEG / 2, lon + CELL_DEG / 2)
            v = _idw(c[0], c[1], pts)
            if v >= threshold or (prone_area is not None and v >= threshold * PRONE_FACTOR
                                  and prone_area.contains(Point(c[1], c[0]))):
                cells.append(box(lon, lat, lon + CELL_DEG, lat + CELL_DEG))
            lon += CELL_DEG
        lat += CELL_DEG
    if not cells:
        return None
    area = unary_union(cells).intersection(populated)
    if area.is_empty:
        return None
    parts = list(area.geoms) if isinstance(area, MultiPolygon) else [area]
    parts = [p for p in parts if isinstance(p, Polygon)]

    def people_in(poly) -> int:
        return sum(1 for la, lo in homes if poly.contains(Point(lo, la)))
    best = max(parts, key=lambda p: (people_in(p), p.area))
    if merge:
        with_people = [p for p in parts if people_in(p) > 0]
        if len(with_people) > 1:
            best = unary_union(with_people).convex_hull
    if min_shelters and shelters:
        inside = sum(1 for la, lo in shelters if best.contains(Point(lo, la)))
        if inside < min_shelters:
            c = best.centroid
            near = sorted(shelters, key=lambda q: (q[0] - c.y) ** 2 + (q[1] - c.x) ** 2)[:min_shelters]
            best = unary_union([best] + [Point(lo, la).buffer(0.004) for la, lo in near]).convex_hull
    # smooth: close small gaps, then simplify to a few dozen corners an official can drag
    shape = best.buffer(0.006).buffer(-0.004).simplify(0.004)
    if isinstance(shape, MultiPolygon):
        shape = max(shape.geoms, key=lambda p: p.area)
    ring = [(round(y, 5), round(x, 5)) for x, y in list(shape.exterior.coords)[:-1]]
    km2 = shape.area * 111.32 * 111.32 * abs(__import__("math").cos(__import__("math").radians((s + n) / 2)))
    inside = [p for p in pts if shape.buffer(CELL_DEG).contains(Point(p.lon, p.lat))] or list(pts)
    top = max(inside, key=lambda p: p.peak)
    return Recommendation(ring, round(km2, 1), len(cells), round(top.peak, 2), people_in(shape),
                          sum(1 for la, lo in shelters if shape.contains(Point(lo, la))), list(top.reasons[:4]))
