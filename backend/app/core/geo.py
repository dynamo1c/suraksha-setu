"""Small, dependency-free geometry helpers.

Kept pure-Python on purpose: the core algorithms must run (and be tested)
anywhere, including on a laptop with no PostGIS. In production the database
does the heavy spatial queries; these helpers are for the decision logic.
Coordinates are always (lat, lon) in degrees.
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

EARTH_RADIUS_M = 6_371_000.0

LatLon = tuple[float, float]


def haversine_m(a: LatLon, b: LatLon) -> float:
    """Great-circle distance in metres between two (lat, lon) points."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def point_in_polygon(pt: LatLon, polygon: Sequence[LatLon]) -> bool:
    """Ray-casting test. `polygon` is a list of (lat, lon) vertices (open or closed ring)."""
    lat, lon = pt
    inside = False
    n = len(polygon)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        lat_i, lon_i = polygon[i]
        lat_j, lon_j = polygon[j]
        if (lon_i > lon) != (lon_j > lon):
            cross_lat = (lat_j - lat_i) * (lon - lon_i) / (lon_j - lon_i) + lat_i
            if lat < cross_lat:
                inside = not inside
        j = i
    return inside


def centroid(points: Iterable[LatLon]) -> LatLon:
    pts = list(points)
    if not pts:
        raise ValueError("centroid of empty set")
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def grid_cell(pt: LatLon, cell_m: float = 500.0) -> tuple[int, int]:
    """Bucket a point into a roughly square grid cell of side `cell_m` metres.

    Used as a cheap stand-in for a mobile-tower coverage area when we do not
    have real tower data: if most phones in a cell go silent together, the
    likely cause is a network outage rather than individual emergencies.
    """
    lat, lon = pt
    dlat = cell_m / 111_320.0
    dlon = cell_m / (111_320.0 * max(math.cos(math.radians(lat)), 1e-6))
    return (int(math.floor(lat / dlat)), int(math.floor(lon / dlon)))
