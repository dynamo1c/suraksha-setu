"""Area severity from official weather and river data.

We do not try to out-predict IMD. This turns the forecasts / observations we
already consume into one explainable 0..1 number per area, so the dashboard can
colour the map and officials can see *why* an area is rated severe.

Components (each 0..1, then weighted):
  * rain_24h   rainfall in the last 24 h, banded like IMD's categories
               (heavy 64.5 mm, very heavy 115.6 mm, extremely heavy 204.5 mm)
  * intensity  heaviest hourly rain in the last 3 h (cloudburst-style downpours)
  * gust       strongest wind gust in the last 3 h (gale 62 km/h ... storm 118 km/h)
  * river      nearest river's discharge relative to its normal (pre-event median),
               faded out with distance from the river
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

from .geo import LatLon, haversine_m

WEIGHTS = {"rain_24h": 0.45, "intensity": 0.15, "gust": 0.15, "river": 0.25}

# (value, score) breakpoints; linear in between, flat outside.
RAIN_24H_BANDS = [(0, 0.0), (15.6, 0.1), (64.5, 0.4), (115.6, 0.6), (204.5, 0.85), (300, 1.0)]
INTENSITY_BANDS = [(0, 0.0), (7.5, 0.3), (35, 0.8), (50, 1.0)]
GUST_BANDS = [(40, 0.0), (62, 0.3), (89, 0.65), (118, 1.0)]

RIVER_RATIO_LOW = 1.5        # up to 1.5x normal flow: nothing unusual
RIVER_RATIO_HIGH = 10.0      # 10x normal flow or more: maximum
RIVER_FULL_WITHIN_M = 3_000  # river fully counts within 3 km ...
RIVER_ZERO_BEYOND_M = 8_000  # ... and not at all beyond 8 km

LEVELS = [(0.6, "SEVERE"), (0.4, "HIGH"), (0.2, "MODERATE"), (0.0, "LOW")]


@dataclass(frozen=True)
class RiverReading:
    name: str
    location: LatLon
    discharge_m3s: float
    normal_m3s: float            # pre-event median; > 0


@dataclass
class Severity:
    score: float                 # 0..1
    level: str                   # LOW | MODERATE | HIGH | SEVERE
    components: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def _banded(x: float, bands: Sequence[tuple[float, float]]) -> float:
    if x <= bands[0][0]:
        return bands[0][1]
    for (x0, y0), (x1, y1) in zip(bands, bands[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return bands[-1][1]


def river_ratio_score(ratio: float) -> float:
    """0 at <=1.5x normal, 1 at >=10x, log scale in between (floods are multiplicative)."""
    if ratio <= RIVER_RATIO_LOW:
        return 0.0
    return min(math.log(ratio / RIVER_RATIO_LOW) / math.log(RIVER_RATIO_HIGH / RIVER_RATIO_LOW), 1.0)


def proximity_weight(distance_m: float) -> float:
    if distance_m <= RIVER_FULL_WITHIN_M:
        return 1.0
    if distance_m >= RIVER_ZERO_BEYOND_M:
        return 0.0
    return 1.0 - (distance_m - RIVER_FULL_WITHIN_M) / (RIVER_ZERO_BEYOND_M - RIVER_FULL_WITHIN_M)


def river_influence(at: LatLon, rivers: Sequence[RiverReading]) -> tuple[float, Optional[RiverReading], float]:
    """(score, river, distance_m) of the river that matters most at this place."""
    best: tuple[float, Optional[RiverReading], float] = (0.0, None, float("inf"))
    for r in rivers:
        if r.normal_m3s <= 0:
            continue
        d = haversine_m(at, r.location)
        s = river_ratio_score(r.discharge_m3s / r.normal_m3s) * proximity_weight(d)
        if s > best[0] or (best[1] is None and d < best[2]):
            best = (s, r, d)
    return best


def assess(rain_24h_mm: float, rain_1h_max_mm: float, gust_kmh: float,
           at: Optional[LatLon] = None, rivers: Sequence[RiverReading] = ()) -> Severity:
    comps = {
        "rain_24h": _banded(rain_24h_mm, RAIN_24H_BANDS),
        "intensity": _banded(rain_1h_max_mm, INTENSITY_BANDS),
        "gust": _banded(gust_kmh, GUST_BANDS),
        "river": 0.0,
    }
    reasons = []
    if rain_24h_mm >= 204.5:
        reasons.append(f"extremely heavy rain: {rain_24h_mm:.0f} mm in 24 h")
    elif rain_24h_mm >= 115.6:
        reasons.append(f"very heavy rain: {rain_24h_mm:.0f} mm in 24 h")
    elif rain_24h_mm >= 64.5:
        reasons.append(f"heavy rain: {rain_24h_mm:.0f} mm in 24 h")
    if rain_1h_max_mm >= 7.5:
        reasons.append(f"intense downpour: {rain_1h_max_mm:.0f} mm in one hour")
    if gust_kmh >= 62:
        reasons.append(f"gale-force gusts: {gust_kmh:.0f} km/h")
    if at is not None and rivers:
        s, r, d = river_influence(at, rivers)
        comps["river"] = s
        if r is not None and s > 0:
            reasons.append(f"{r.name} at {r.discharge_m3s / r.normal_m3s:.1f}x normal flow, {d / 1000:.1f} km away")

    score = round(min(sum(WEIGHTS[k] * v for k, v in comps.items()), 1.0), 3)
    level = next(name for threshold, name in LEVELS if score >= threshold)
    return Severity(score, level, {k: round(v, 3) for k, v in comps.items()}, reasons)
