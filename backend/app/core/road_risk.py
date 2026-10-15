"""Road flood-risk model: which key roads are likely to go under water right now.

An explainable, rule-based score (no black box): every number below can be read
out to a judge or an official. For each road corridor:

  hazard (changes with the weather, 0..1)
    * rain_24h   rain in the last 24 h at the nearest weather cell (IMD bands)   .55
    * intensity  heaviest hourly rain in the last 3 h                             .15
    * river      the linked river's discharge vs its normal, faded with distance .30

  susceptibility (fixed per road, 0..1)
    * low_lying  how close to sea level the road is (approx. SRTM elevation)     .45
    * water      how close it runs to a river, lake, marsh or creek               .35
    * history    flooded in an earlier event (2015 / 2023 reports)                .20

  risk = hazard x (0.4 + 0.6 x susceptibility)

So a dry day is always LOW (no rain, normal rivers), while the same storm makes a
road through the Pallikaranai marsh SEVERE long before a road on higher ground.
Bands are the same as the area severity: MODERATE .2, HIGH .4, SEVERE .6.

The corridors are real roads (geometry from OpenStreetMap) that flooded in the 2015 floods
and/or Cyclone Michaung (Dec 2023). Elevations are approximate SRTM values and distances
to water are read off the map: DEMO data, not survey data.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

from .geo import LatLon, centroid
from .severity import INTENSITY_BANDS, LEVELS, RAIN_24H_BANDS, RiverReading, _banded, river_ratio_score

HAZARD_WEIGHTS = {"rain_24h": 0.55, "intensity": 0.15, "river": 0.30}
SUSCEPTIBILITY_WEIGHTS = {"low_lying": 0.45, "water": 0.35, "history": 0.20}
BASE_FACTOR = 0.4                      # even a well-drained road floods in a big enough storm

ELEVATION_BANDS = [(2, 1.0), (6, 0.8), (12, 0.4), (25, 0.1), (35, 0.0)]       # metres ASL -> 0..1
WATER_BANDS = [(0, 1.0), (200, 1.0), (1000, 0.4), (2000, 0.0)]                 # metres to water
RIVER_DISTANCE_BANDS = [(0, 1.0), (500, 1.0), (3000, 0.0)]                     # river influence on a road
LOW_LYING_REASON_M = 10
NEAR_WATER_REASON_M = 1000

ROAD_HALF_WIDTH_M = 40                 # blocked area = the road +-40 m


@dataclass(frozen=True)
class Water:
    label: str                         # e.g. "Adyar river"
    distance_m: float                  # closest approach of the road
    river: Optional[str] = None        # name prefix of a GloFAS river reading that drives it, if any


@dataclass(frozen=True)
class Corridor:
    id: str
    name: str
    area: str                          # neighbourhood, for the dashboard
    points: tuple[LatLon, ...]         # centre line (lat, lon)
    elevation_m: float
    water: tuple[Water, ...] = ()
    flooded_before: str = ""           # e.g. "2015, 2023"; empty = no record

    @property
    def middle(self) -> LatLon:
        return centroid(self.points)


@dataclass
class RoadRisk:
    corridor_id: str
    score: float                       # 0..1
    level: str                         # LOW | MODERATE | HIGH | SEVERE
    hazard: float
    susceptibility: float
    components: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def _w(label, d, river=None):
    return Water(label, d, river)


# Centre lines follow the real roads: named OpenStreetMap ways (data/osm/chennai.osm.pbf) joined
# with GraphHopper car routes along them, simplified to ~15 m.
CORRIDORS: tuple[Corridor, ...] = (
    Corridor("VEL-MAIN", "Velachery Main Rd (Velachery - Guindy)", "Velachery",
             ((13.01053, 80.22283), (13.00668, 80.22074), (13.0028, 80.21977), (13.00154, 80.21859),
              (12.99833, 80.2167), (12.99581, 80.21673), (12.99482, 80.21725), (12.9901, 80.22072),
              (12.9878, 80.22307), (12.98597, 80.22298), (12.98511, 80.22326), (12.98108, 80.22101),
              (12.97609, 80.22133)), 6,
             (_w("Velachery lake", 350, "Pallikaranai"),), "2015, 2023"),
    Corridor("VEL-TAM", "Velachery - Tambaram Rd (Velachery - Medavakkam)", "Pallikaranai",
             ((12.97491, 80.22053), (12.9512, 80.21119), (12.94343, 80.20808), (12.94069, 80.20589),
              (12.9349, 80.20404), (12.93094, 80.20302), (12.92853, 80.20225), (12.92831, 80.19968),
              (12.9271, 80.1979), (12.92218, 80.19735), (12.91966, 80.1965), (12.91705, 80.19408),
              (12.91737, 80.19027), (12.92045, 80.18574)), 4,
             (_w("Pallikaranai marsh", 150, "Pallikaranai"),), "2015, 2023"),
    Corridor("PAL-200", "Pallavaram - Thoraipakkam 200 Ft Radial Rd (across the marsh)", "Pallikaranai",
             ((12.94905, 80.2407), (12.94983, 80.23673), (12.95007, 80.23348), (12.94935, 80.22119),
              (12.94846, 80.21135), (12.94872, 80.20669), (12.94854, 80.19556)), 3,
             (_w("Pallikaranai marsh", 0, "Pallikaranai"),), "2015, 2023"),
    Corridor("OMR-PTS", "Rajiv Gandhi Salai / OMR (Perungudi - Sholinganallur)", "Thoraipakkam",
             ((12.96581, 80.24758), (12.95375, 80.24242), (12.94672, 80.23994), (12.943, 80.23689),
              (12.93957, 80.23572), (12.93454, 80.23317), (12.9304, 80.23167), (12.90796, 80.22842),
              (12.90005, 80.22783)), 5,
             (_w("Buckingham canal", 300), _w("Pallikaranai marsh", 600, "Pallikaranai")), "2015, 2023"),
    Corridor("PER-SHO", "Semmozhi Salai (Medavakkam - Sholinganallur, via Perumbakkam)", "Perumbakkam",
             ((12.92051, 80.19667), (12.91947, 80.19649), (12.91699, 80.19424), (12.91276, 80.19514),
              (12.90785, 80.19859), (12.90733, 80.2042), (12.90498, 80.20921), (12.90185, 80.21734),
              (12.90119, 80.22246), (12.90102, 80.2275)), 6,
             (_w("Pallikaranai marsh (south)", 250, "Pallikaranai"),), "2015, 2023"),
    Corridor("MAD-KIL", "Madipakkam - Kilkattalai (Mount - Medavakkam Rd)", "Madipakkam",
             ((12.96899, 80.19908), (12.9688, 80.195), (12.96901, 80.18992), (12.96332, 80.18774),
              (12.96006, 80.18716), (12.95595, 80.187), (12.95269, 80.18645), (12.95124, 80.18591)), 8,
             (_w("Madipakkam / Kilkattalai lake channel", 300, "Pallikaranai"),), "2015, 2023"),
    Corridor("MUD-RD", "Tambaram - Mudichur Rd (Tambaram West - Mudichur)", "Mudichur",
             ((12.92589, 80.10955), (12.92579, 80.10602), (12.9255, 80.10422), (12.92561, 80.10184),
              (12.92443, 80.09897), (12.92238, 80.09564), (12.92078, 80.08933), (12.91975, 80.08728),
              (12.91935, 80.08471), (12.91806, 80.08112), (12.91555, 80.07839), (12.91552, 80.07371),
              (12.91456, 80.07173), (12.91253, 80.07041), (12.90933, 80.06912), (12.90598, 80.06646),
              (12.90255, 80.06551)), 22,
             (_w("Adyar river (upper reach)", 250, "Adyar"),), "2015, 2023"),
    Corridor("GST-TAM", "GST Rd (Tambaram - Perungalathur)", "Tambaram",
             ((12.92648, 80.11774), (12.92014, 80.11132), (12.91753, 80.1081), (12.91413, 80.10218),
              (12.9113, 80.10151), (12.91036, 80.10099), (12.90868, 80.09832)), 30,
             (_w("Peerkankaranai lake", 500),), ""),
    Corridor("ADY-SAI", "Anna Salai - Saidapet (Maraimalai Adigal) bridge over the Adyar", "Saidapet",
             ((13.02495, 80.22958), (13.02338, 80.22748), (13.02197, 80.2262), (13.01958, 80.22455),
              (13.01886, 80.22448), (13.01675, 80.22527), (13.01585, 80.2253), (13.01459, 80.22409),
              (13.01254, 80.22141)), 6,
             (_w("Adyar river", 50, "Adyar"),), "2015"),
    Corridor("ADY-KOT", "Kotturpuram bridge - Gandhi Mandapam Rd (Adyar)", "Kotturpuram",
             ((13.02677, 80.244), (13.02028, 80.24177), (13.01594, 80.24063), (13.01434, 80.24043),
              (13.00973, 80.24053), (13.00687, 80.24026)), 5,
             (_w("Adyar river", 0, "Adyar"),), "2015"),
    Corridor("COO-PHR", "Poonamallee High Rd / EVR Periyar Salai (Arumbakkam - Kilpauk), Cooum", "Aminjikarai",
             ((13.07872, 80.24998), (13.07798, 80.24619), (13.07749, 80.24184), (13.0755, 80.23295),
              (13.07411, 80.22907), (13.07381, 80.22634), (13.0742, 80.22183), (13.07528, 80.21483),
              (13.07695, 80.21176), (13.07713, 80.20966), (13.077, 80.20693)), 8,
             (_w("Cooum river", 250, "Cooum"),), "2015"),
    Corridor("KOS-MAN", "Thiruvottriyur - Ponneri Rd (Ennore - Vallur), Kosasthalaiyar", "Ennore",
             ((13.23991, 80.27408), (13.23021, 80.27405), (13.22426, 80.2736), (13.21805, 80.2728),
              (13.20532, 80.27023), (13.20024, 80.26963), (13.17838, 80.27016), (13.17676, 80.27034),
              (13.16976, 80.27201)), 4,
             (_w("Kosasthalaiyar backwaters", 300, "Kosasthalaiyar"),), "2015, 2023"),
    Corridor("KOS-ENN", "Chennai - Ennore Expressway (Ennore creek)", "Ennore",
             ((13.21952, 80.32696), (13.21472, 80.32557), (13.21102, 80.32304), (13.20475, 80.32103),
              (13.20324, 80.31826), (13.20134, 80.31623), (13.199, 80.31575), (13.19541, 80.31416),
              (13.19099, 80.31338), (13.1867, 80.31675), (13.18314, 80.31629), (13.17534, 80.31287),
              (13.16915, 80.31086), (13.16624, 80.30797), (13.16462, 80.30696), (13.16009, 80.30596)), 3,
             (_w("Ennore creek / Kosasthalaiyar mouth", 150, "Kosasthalaiyar"),), "2023"),
    Corridor("ANNA-TEY", "Anna Salai (Teynampet - Gemini)", "Teynampet",
             ((13.06145, 80.26238), (13.05816, 80.25818), (13.05632, 80.25639), (13.05343, 80.25248),
              (13.04954, 80.24982), (13.04712, 80.24859), (13.03855, 80.24681)), 12, (), ""),
)

BY_ID = {c.id: c for c in CORRIDORS}


def _river_for(key: str, rivers: Sequence[RiverReading]) -> Optional[RiverReading]:
    k = key.lower()
    return next((r for r in rivers if r.name.lower().startswith(k) and r.normal_m3s > 0), None)


def _times(x: float) -> str:
    return f"{x:.1f}x" if x < 10 else f"{x:.0f}x"


def susceptibility(c: Corridor) -> tuple[float, dict[str, float]]:
    comps = {
        "low_lying": _banded(c.elevation_m, ELEVATION_BANDS),
        "water": max((_banded(w.distance_m, WATER_BANDS) for w in c.water), default=0.0),
        "history": 1.0 if c.flooded_before else 0.0,
    }
    return sum(SUSCEPTIBILITY_WEIGHTS[k] * v for k, v in comps.items()), comps


def assess(c: Corridor, rain_24h_mm: float, rain_1h_max_mm: float,
           rivers: Sequence[RiverReading] = ()) -> RoadRisk:
    """Risk of this road flooding now, with the reasons in plain words."""
    river_score, river_reason = 0.0, None
    for w in c.water:
        r = _river_for(w.river, rivers) if w.river else None
        if r is None:
            continue
        ratio = r.discharge_m3s / r.normal_m3s
        s = river_ratio_score(ratio) * _banded(w.distance_m, RIVER_DISTANCE_BANDS)
        if s > river_score:
            river_score = s
            river_reason = f"{w.label} {_times(ratio)} normal flow ({w.distance_m:.0f} m away)"

    hz = {
        "rain_24h": _banded(rain_24h_mm, RAIN_24H_BANDS),
        "intensity": _banded(rain_1h_max_mm, INTENSITY_BANDS),
        "river": river_score,
    }
    hazard = sum(HAZARD_WEIGHTS[k] * v for k, v in hz.items())
    sus, sc = susceptibility(c)
    score = round(min(hazard * (BASE_FACTOR + (1 - BASE_FACTOR) * sus), 1.0), 3)
    level = next(name for threshold, name in LEVELS if score >= threshold)

    reasons = []
    if rain_24h_mm >= 15.6:
        reasons.append(f"{rain_24h_mm:.0f} mm rain in 24 h")
    if rain_1h_max_mm >= 7.5:
        reasons.append(f"{rain_1h_max_mm:.0f} mm in one hour")
    if river_reason:
        reasons.append(river_reason)
    if c.elevation_m <= LOW_LYING_REASON_M:
        reasons.append(f"Low-lying ({c.elevation_m:.0f} m above sea level)")
    near = min(c.water, key=lambda w: w.distance_m, default=None)
    if near is not None and near.distance_m <= NEAR_WATER_REASON_M and not (river_reason and near.label in river_reason):
        reasons.append(f"Next to {near.label} ({near.distance_m:.0f} m)")
    if c.flooded_before:
        reasons.append(f"Flooded before ({c.flooded_before})")

    comps = {k: round(v, 3) for k, v in {**hz, **sc}.items()}
    return RoadRisk(c.id, score, level, round(hazard, 3), round(sus, 3), comps, reasons)


# ---------- geometry: a road centre line -> the polygon routing must avoid ----------

def buffer_line(points: Sequence[LatLon], half_width_m: float = ROAD_HALF_WIDTH_M) -> list[LatLon]:
    """Closed polygon around a polyline, `half_width_m` either side (mitred corners).

    Good enough for gently bending roads a few km long; works in a local flat
    projection around the first point.
    """
    if len(points) < 2:
        raise ValueError("need at least two points")
    lat0 = points[0][0]
    ky = 111_320.0
    kx = 111_320.0 * math.cos(math.radians(lat0))
    xy = [(lon * kx, lat * ky) for lat, lon in points]

    def normal(i, j):
        dx, dy = xy[j][0] - xy[i][0], xy[j][1] - xy[i][1]
        n = math.hypot(dx, dy) or 1.0
        return (-dy / n, dx / n)

    left, right = [], []
    for i, (x, y) in enumerate(xy):
        normals = []
        if i > 0:
            normals.append(normal(i - 1, i))
        if i < len(xy) - 1:
            normals.append(normal(i, i + 1))
        nx = sum(n[0] for n in normals)
        ny = sum(n[1] for n in normals)
        length = math.hypot(nx, ny) or 1.0
        nx, ny = nx / length, ny / length
        # Mitre: keep the full width at a bend (capped so sharp turns do not spike).
        cos_half = max(nx * normals[0][0] + ny * normals[0][1], 0.5)
        d = half_width_m / cos_half
        left.append((x + nx * d, y + ny * d))
        right.append((x - nx * d, y - ny * d))
    ring = left + right[::-1]
    ring.append(ring[0])
    return [(y / ky, x / kx) for x, y in ring]
