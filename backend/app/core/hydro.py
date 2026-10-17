"""All-India river gauges and flood-status rules (pure Python, no I/O).

Live discharge comes from GloFAS (Open-Meteo Flood API, ~5 km grid, daily) and, when a key
is configured, Google's Flood Forecasting API. GloFAS has no official danger levels, so each
gauge's thresholds are percentiles of its own 2023-2024 daily record (scripts/build_gauges.py,
stored in app/data/gauges.json):

    normal  = median (p50)     warning = p90     danger = p98     extreme = p99.8

They are *derived* levels for the demo, not Central Water Commission danger marks.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

SEVERITIES = ("NORMAL", "WARNING", "DANGER", "EXTREME_DANGER")
PERCENTILES = {"normal": 50, "warning": 90, "danger": 98, "extreme": 99.8}
TREND_BAND = 0.10            # +-10 % over the next 2 days counts as rising / falling


@dataclass(frozen=True)
class Gauge:
    id: str
    name: str                # station / city
    river: str
    state: str
    lat: float               # where the river is; the GloFAS cell used is picked near it
    lon: float


GAUGES: tuple[Gauge, ...] = (
    # Chennai / Tamil Nadu
    Gauge("adyar-chennai", "Saidapet, Chennai", "Adyar", "Tamil Nadu", 13.025, 80.225),
    Gauge("cooum-chennai", "Chetpet, Chennai", "Cooum", "Tamil Nadu", 13.075, 80.225),
    Gauge("kosa-ennore", "Ennore, North Chennai", "Kosasthalaiyar", "Tamil Nadu", 13.225, 80.275),
    Gauge("pallikaranai", "Pallikaranai catchment, Chennai", "Pallikaranai inflow", "Tamil Nadu", 12.925, 80.175),
    Gauge("cauvery-trichy", "Tiruchirappalli", "Cauvery", "Tamil Nadu", 10.850, 78.690),
    # South India
    Gauge("cauvery-krs", "Srirangapatna (below KRS)", "Cauvery", "Karnataka", 12.420, 76.680),
    Gauge("krishna-vijayawada", "Vijayawada", "Krishna", "Andhra Pradesh", 16.505, 80.600),
    Gauge("godavari-rajahmundry", "Rajahmundry", "Godavari", "Andhra Pradesh", 16.970, 81.770),
    Gauge("periyar-aluva", "Aluva", "Periyar", "Kerala", 10.110, 76.350),
    Gauge("chaliyar-mavoor", "Mavoor (Wayanad catchment)", "Chaliyar", "Kerala", 11.260, 75.940),
    Gauge("tungabhadra-kurnool", "Kurnool", "Tungabhadra", "Andhra Pradesh", 15.830, 78.040),
    # East & North-East
    Gauge("brahmaputra-guwahati", "Guwahati", "Brahmaputra", "Assam", 26.190, 91.740),
    Gauge("brahmaputra-dibrugarh", "Dibrugarh", "Brahmaputra", "Assam", 27.490, 94.910),
    Gauge("mahanadi-cuttack", "Cuttack", "Mahanadi", "Odisha", 20.470, 85.880),
    Gauge("ganga-patna", "Patna", "Ganga", "Bihar", 25.630, 85.150),
    Gauge("kosi-baltara", "Baltara", "Kosi", "Bihar", 25.530, 86.720),
    # North & West
    Gauge("yamuna-delhi", "Old Railway Bridge, Delhi", "Yamuna", "Delhi", 28.660, 77.250),
    Gauge("ganga-varanasi", "Varanasi", "Ganga", "Uttar Pradesh", 25.310, 83.020),
    Gauge("narmada-bharuch", "Bharuch", "Narmada", "Gujarat", 21.710, 72.990),
    Gauge("sabarmati-ahmedabad", "Ahmedabad", "Sabarmati", "Gujarat", 23.030, 72.580),
)
BY_ID = {g.id: g for g in GAUGES}


@dataclass(frozen=True)
class Thresholds:
    normal: float
    warning: float
    danger: float
    extreme: float


def percentile(values: Sequence[float], p: float) -> float:
    """Linear-interpolated percentile (p in 0..100) of the non-missing values."""
    xs = sorted(v for v in values if v is not None)
    if not xs:
        return 0.0
    k = (len(xs) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def thresholds_from(history: Sequence[float]) -> Thresholds:
    t = {k: percentile(history, p) for k, p in PERCENTILES.items()}
    # Keep the levels strictly increasing even for flat records.
    w = max(t["warning"], t["normal"] * 1.2, 0.1)
    d = max(t["danger"], w * 1.2)
    e = max(t["extreme"], d * 1.2)
    return Thresholds(round(t["normal"], 2), round(w, 2), round(d, 2), round(e, 2))


def severity(q: Optional[float], th: Thresholds) -> str:
    if q is None:
        return "NORMAL"
    if q >= th.extreme:
        return "EXTREME_DANGER"
    if q >= th.danger:
        return "DANGER"
    if q >= th.warning:
        return "WARNING"
    return "NORMAL"


def trend(today: Optional[float], ahead: Sequence[Optional[float]]) -> str:
    """RISING / FALLING if the next two days move more than 10 % from today, else STEADY."""
    nxt = [v for v in ahead[:2] if v is not None]
    if today is None or not nxt:
        return "STEADY"
    peak, low = max(nxt), min(nxt)
    if peak > today * (1 + TREND_BAND) and peak - today >= 0.5:
        return "RISING"
    if low < today * (1 - TREND_BAND) and today - low >= 0.5:
        return "FALLING"
    return "STEADY"


def worst(a: str, b: str) -> str:
    return a if SEVERITIES.index(a) >= SEVERITIES.index(b) else b


# Google Flood Hub severities -> ours (Google: EXTREME, SEVERE, ABOVE_NORMAL, NO_FLOODING, UNKNOWN).
GOOGLE_SEVERITY = {"EXTREME": "EXTREME_DANGER", "SEVERE": "DANGER", "ABOVE_NORMAL": "WARNING", "NO_FLOODING": "NORMAL"}
GOOGLE_TREND = {"RISE": "RISING", "FALL": "FALLING", "NO_CHANGE": "STEADY"}


# ---------- live weather grid ----------

INDIA_GRID = {"lat0": 6.0, "lat1": 36.0, "lon0": 66.0, "lon1": 99.0, "step": 3.0}
# Coarse ring around it (Arabian Sea, Bay of Bengal, Indian Ocean, Central / South-East Asia) so the
# wind field does not end at India's box when zoomed out. 6 degrees, refreshed every 3 h (352 points).
OUTER_GRID = {"lat0": -30.0, "lat1": 60.0, "lon0": 20.0, "lon1": 146.0, "step": 6.0}


# Rough outline of India and its seas (lat, lon), for the "strongest wind / most rain" extremes, so a
# windy Tibetan plateau or Pakistan point is not reported as India's worst. Deliberately coarse (the
# grid is 3 degrees): it keeps the Bay of Bengal, Arabian Sea, Andaman and Lakshadweep waters, and
# cannot cut out Bangladesh or Sri Lanka.
INDIA_WATCH = [
    (37.0, 74.0), (35.5, 80.0), (32.5, 79.0), (30.2, 81.0), (29.0, 80.5), (27.3, 84.0), (26.5, 88.0),
    (28.0, 88.2), (27.8, 92.0), (28.3, 97.0), (27.0, 97.0), (26.0, 95.0), (24.0, 94.0), (22.0, 93.3),
    (20.0, 92.5), (13.0, 95.0), (6.0, 94.5), (5.0, 80.0), (6.0, 76.0), (8.0, 71.0), (15.0, 70.0),
    (20.0, 66.5), (23.6, 68.2), (25.0, 70.5), (27.8, 71.0), (30.0, 74.0), (32.5, 74.5),
]


def in_india_watch(lat: float, lon: float) -> bool:
    from .geo import point_in_polygon
    return point_in_polygon((lat, lon), INDIA_WATCH)


def grid_points(spec: dict = INDIA_GRID) -> list[tuple[float, float]]:
    """Regular lat/lon grid (south to north, west to east) used for the live wind/rain overlay."""
    lats, lons = [], []
    x = spec["lat0"]
    while x <= spec["lat1"] + 1e-9:
        lats.append(round(x, 3))
        x += spec["step"]
    x = spec["lon0"]
    while x <= spec["lon1"] + 1e-9:
        lons.append(round(x, 3))
        x += spec["step"]
    return [(la, lo) for la in lats for lo in lons]
