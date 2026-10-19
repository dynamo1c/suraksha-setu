"""Convert between (lat, lon) used everywhere in the app and PostGIS geometry (lon, lat)."""
from __future__ import annotations

from typing import Sequence

from geoalchemy2.shape import to_shape as _geo_to_shape
from shapely import wkt as _wkt

from ..core.geo import LatLon


def to_shape(geom):
    """Shapely geometry from a PostGIS value OR from our own "SRID=4326;..." WKT string. A column set
    in this request (e.g. a just-declared emergency's zone) still holds the string until it is
    reloaded from the database; geoalchemy's to_shape would raise on it."""
    if isinstance(geom, str):
        return _wkt.loads(geom.split(";", 1)[1] if geom.upper().startswith("SRID=") else geom)
    return _geo_to_shape(geom)


def point_wkt(lat: float, lon: float) -> str:
    return f"SRID=4326;POINT({lon} {lat})"


def polygon_wkt(ring: Sequence[LatLon]) -> str:
    pts = list(ring)
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    return "SRID=4326;POLYGON((" + ", ".join(f"{lon} {lat}" for lat, lon in pts) + "))"


def circle_wkt(lat: float, lon: float, radius_m: float, sides: int = 16) -> str:
    """Approximate circle polygon, used to turn a sensor or reported point into a blocked area."""
    import math
    dlat = radius_m / 111_320.0
    dlon = radius_m / (111_320.0 * math.cos(math.radians(lat)))
    ring = [(lat + dlat * math.sin(2 * math.pi * i / sides), lon + dlon * math.cos(2 * math.pi * i / sides))
            for i in range(sides)]
    return polygon_wkt(ring)


def to_latlon(geom) -> LatLon:
    p = to_shape(geom)
    return (p.y, p.x)


def to_ring(geom) -> list[LatLon]:
    poly = to_shape(geom)
    return [(y, x) for x, y in poly.exterior.coords]


def to_geojson_line(geom) -> dict:
    return {"type": "LineString", "coordinates": [[x, y] for x, y in to_shape(geom).coords]}


def to_geojson_polygon(geom) -> dict:
    return {"type": "Polygon", "coordinates": [[[x, y] for x, y in to_shape(geom).exterior.coords]]}
