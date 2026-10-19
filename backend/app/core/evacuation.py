"""Evacuate before the flood: when will an area become dangerous, and when must each household leave.

The same explainable severity model as the dashboard's area grid (core/severity.py) is run on the
NEXT 24 hours of the forecast (rain, gusts) and the river forecast, hour by hour:

    score(h) = severity of the 24 h of rain ending at h, the heaviest hour and strongest gust in
               the 3 h before h, and the river forecast for that day (faded by distance)

Levels for an area (officials decide; nothing is issued automatically):
    EVACUATE  the area is already SEVERE (its official severity), or the forecast reaches SEVERE
              (score >= 0.6) within 6 h
    WARNING   SEVERE within 12 h, or HIGH (>= 0.4) within 6 h          -> "prepare to leave"
    WATCH     HIGH within 24 h                                           -> "be ready"

Leave-by for a household = impact time - its travel time to its shelter - a safety margin.
Households with elderly, disabled or pregnant members are told FIRST (wave 1) and get an extra hour,
because they need longer to move. This only orders the warnings; shelter allocation never uses
these counts (the user's rule).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, Sequence

from . import severity as sv

HORIZON_H = 24
SEVERE, HIGH = 0.6, 0.4
SAFETY_MARGIN = timedelta(minutes=45)
VULNERABLE_EXTRA = timedelta(minutes=60)
WAVE_GAP = timedelta(minutes=10)           # wave 2 (everyone else) goes this long after wave 1
LEVEL_ORDER = {"NONE": 0, "WATCH": 1, "WARNING": 2, "EVACUATE": 3}


@dataclass(frozen=True)
class Hour:
    at: datetime                 # end of the hour
    rain_mm: float
    gust_kmh: float = 0.0


@dataclass(frozen=True)
class RiverDay:
    day: datetime                # start of the day
    ratio: float                 # discharge / normal
    name: str
    distance_m: float


@dataclass
class Projection:
    at: datetime
    score: float
    level: str                   # severity.LEVELS name
    reasons: list[str]


@dataclass
class Outlook:
    level: str                   # EVACUATE | WARNING | WATCH | NONE
    impact_at: Optional[datetime]       # first hour forecast SEVERE (or now if already severe)
    high_at: Optional[datetime]         # first hour forecast HIGH
    peak: float
    peak_at: Optional[datetime]
    reasons: list[str] = field(default_factory=list)
    hours: list[Projection] = field(default_factory=list)


def _river_component(day_ratio: Optional[RiverDay]) -> tuple[float, Optional[str]]:
    if day_ratio is None:
        return 0.0, None
    s = sv.river_ratio_score(day_ratio.ratio) * sv.proximity_weight(day_ratio.distance_m)
    if s <= 0:
        return 0.0, None
    return s, f"{day_ratio.name} forecast {day_ratio.ratio:.1f}x normal flow, {day_ratio.distance_m / 1000:.1f} km away"


def project(hours: Sequence[Hour], now: datetime, rivers: Sequence[RiverDay] = (),
            horizon_h: int = HORIZON_H) -> list[Projection]:
    """Severity for each of the next `horizon_h` hours. `hours` should include the past 24 h too
    (the rain already fallen counts towards the 24 h total)."""
    hs = sorted(hours, key=lambda h: h.at)
    out = []
    for k in range(1, horizon_h + 1):
        t = now + timedelta(hours=k)
        win24 = [h for h in hs if t - timedelta(hours=24) < h.at <= t]
        win3 = [h for h in hs if t - timedelta(hours=3) < h.at <= t]
        if not win24:
            continue
        rain24 = sum(h.rain_mm for h in win24)
        r1 = max((h.rain_mm for h in win3), default=0.0)
        gust = max((h.gust_kmh for h in win3), default=0.0)
        base = sv.assess(rain24, r1, gust)
        day = max((r for r in rivers if r.day <= t), key=lambda r: (r.day, r.ratio), default=None)
        rc, why = _river_component(day)
        score = round(min(1.0, base.score + sv.WEIGHTS["river"] * rc), 3)
        level = next(name for threshold, name in sv.LEVELS if score >= threshold)
        out.append(Projection(t, score, level, base.reasons + ([why] if why else [])))
    return out


def decide(proj: Sequence[Projection], now: datetime, zone_severity: float = 0.0) -> Outlook:
    severe = next((p for p in proj if p.score >= SEVERE), None)
    high = next((p for p in proj if p.score >= HIGH), None)
    peak = max(proj, key=lambda p: p.score, default=None)
    impact_at = now if zone_severity >= SEVERE else (severe.at if severe else None)
    high_at = now if zone_severity >= HIGH else (high.at if high else None)

    def within(t: Optional[datetime], h: float) -> bool:
        return t is not None and t - now <= timedelta(hours=h)

    if zone_severity >= SEVERE or within(severe.at if severe else None, 6):
        level = "EVACUATE"
    elif within(severe.at if severe else None, 12) or within(high_at, 6):
        level = "WARNING"
    elif within(high_at, 24):
        level = "WATCH"
    else:
        level = "NONE"
    reasons = []
    if zone_severity >= HIGH:
        reasons.append(f"official severity {zone_severity:.0%} now")
    src = severe or high or peak
    if src is not None:
        reasons += src.reasons[:3]
    if severe and severe.at > now:
        reasons.append(f"forecast reaches SEVERE in {_in(severe.at - now)}")
    elif high and high.at > now and not severe:
        reasons.append(f"forecast reaches HIGH in {_in(high.at - now)}")
    return Outlook(level, impact_at, high_at, peak.score if peak else 0.0, peak.at if peak else None, reasons, list(proj))


def _in(d: timedelta) -> str:
    h = d.total_seconds() / 3600
    return f"{round(h * 60)} min" if h < 1 else f"{h:.0f} h"


def leave_by(impact_at: datetime, travel_s: Optional[float], vulnerable: bool, now: datetime) -> datetime:
    """When this household must set off. Never earlier than now (then it is "leave now")."""
    travel = timedelta(seconds=travel_s if travel_s else 30 * 60)       # unknown route: assume 30 min
    t = impact_at - travel - SAFETY_MARGIN - (VULNERABLE_EXTRA if vulnerable else timedelta(0))
    return max(t, now)


def wave_time(issued_at: datetime, vulnerable: bool, lb: datetime) -> datetime:
    """Wave 1 (households with elderly, disabled or pregnant members) at once; the rest after
    WAVE_GAP, unless their own leave-by is closer than that."""
    if vulnerable:
        return issued_at
    return min(issued_at + WAVE_GAP, max(issued_at, lb - WAVE_GAP))
