"""Stranded-person detection.

Turns raw location pings into a short, ranked list of rescue tasks.

The naive rule ("phone went silent -> alert") fails in a real cyclone: towers
and power fail, thousands of phones go silent together, and rescuers drown in
alerts. So every person gets an *explainable* score built from several signals,
and nearby flagged people are merged into one rescue task.

Signals (each adds to a 0-100 score, and each adds a human-readable reason):
  * SOS pressed                         -> immediate top priority
  * severity of the hazard zone at the last known location
  * silence: how long since the last ping, relative to the expected interval
  * dwell: still pinging, but stuck inside a hazard zone for too long
  * seen only once (pinged at the start of the emergency, then nothing)
  * low battery at last ping            -> phone probably dead, can't call for help
  * area-wide silence                   -> likely network outage; the individual
                                           silence signal is weighted down, and the
                                           whole area is reported as one cluster
Checked-in / marked-safe people score 0.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Sequence

from .geo import LatLon, centroid, grid_cell, haversine_m, point_in_polygon

# Tunables (exposed so the dashboard can show / adjust them)
EXPECTED_PING_S = 15 * 60          # emergency mode pings every 15 min
SILENT_AFTER_INTERVALS = 2         # silent once 2 pings are missed
SILENCE_CAP_INTERVALS = 8          # silence signal maxes out after 8 missed pings (2 h)
# Dwell: still pinging but not leaving a hazard zone. Many families sensibly wait upstairs,
# so dwell alone builds slowly: WATCH after 2 h; in a severe (90%) zone RESCUE after ~4.5 h.
DWELL_THRESHOLD_S = 2 * 60 * 60
DWELL_CAP_S = 6 * 60 * 60
DWELL_BASE_PTS = 10.0
DWELL_MAX_EXTRA_PTS = 15.0
LOW_BATTERY_PCT = 15
OUTAGE_CELL_M = 500.0              # stand-in for a tower's coverage area
OUTAGE_RATIO = 0.6                 # >=60 % of phones in a cell silent -> outage
OUTAGE_MIN_PHONES = 5
CLUSTER_RADIUS_M = 300.0

SOS_PRIORITY_BONUS = 25.0         # a confirmed SOS outranks risk inferred from silence alone
MAX_TASK_REASONS = 5

RESCUE_THRESHOLD = 60
WATCH_THRESHOLD = 30


@dataclass(frozen=True)
class HazardZone:
    id: str
    polygon: Sequence[LatLon]
    severity: float                  # 0..1
    kind: str = "flood"              # flood | surge | landslide | wind


@dataclass
class PersonStatus:
    id: str
    last_location: Optional[LatLon]
    last_ping_at: Optional[datetime]
    ping_count: int = 0
    battery_pct: Optional[int] = None
    dwell_in_hazard_s: float = 0.0   # continuous time inside a hazard zone, up to the last ping
    checked_in: bool = False
    marked_safe: bool = False
    sos: bool = False
    group_id: Optional[str] = None


@dataclass
class Assessment:
    person_id: str
    score: float
    status: str                      # RESCUE | WATCH | OK | SAFE | UNKNOWN
    reasons: list[str] = field(default_factory=list)
    hazard: Optional[str] = None
    silent: bool = False
    outage_area: bool = False


@dataclass
class RescueTask:
    id: str
    location: LatLon
    person_ids: list[str]
    max_score: float
    priority: float
    outage_area: bool
    reasons: list[str]

    @property
    def people(self) -> int:
        return len(self.person_ids)


def hazard_at(pt: LatLon, zones: Sequence[HazardZone]) -> Optional[HazardZone]:
    """Most severe zone containing the point, or None."""
    best = None
    for z in zones:
        if point_in_polygon(pt, z.polygon) and (best is None or z.severity > best.severity):
            best = z
    return best


def _silence_s(p: PersonStatus, now: datetime) -> Optional[float]:
    if p.last_ping_at is None:
        return None
    return max((now - p.last_ping_at).total_seconds(), 0.0)


def outage_cells(people: Sequence[PersonStatus], now: datetime) -> set[tuple[int, int]]:
    """Grid cells where most phones went silent together (likely tower/power failure)."""
    total: Counter = Counter()
    silent: Counter = Counter()
    for p in people:
        if p.last_location is None or p.checked_in:
            continue
        c = grid_cell(p.last_location, OUTAGE_CELL_M)
        total[c] += 1
        s = _silence_s(p, now)
        if s is not None and s >= SILENT_AFTER_INTERVALS * EXPECTED_PING_S:
            silent[c] += 1
    return {c for c, n in total.items() if n >= OUTAGE_MIN_PHONES and silent[c] / n >= OUTAGE_RATIO}


def assess(p: PersonStatus, zones: Sequence[HazardZone], now: datetime,
           outages: set[tuple[int, int]] = frozenset()) -> Assessment:
    if p.sos:
        return Assessment(p.id, 100.0, "RESCUE", ["SOS pressed"])
    if p.checked_in or p.marked_safe:
        return Assessment(p.id, 0.0, "SAFE", ["checked in at shelter" if p.checked_in else "marked safe"])
    if p.last_location is None:
        return Assessment(p.id, 0.0, "UNKNOWN", ["no location ever received"])

    a = Assessment(p.id, 0.0, "OK")
    z = hazard_at(p.last_location, zones)
    a.outage_area = grid_cell(p.last_location, OUTAGE_CELL_M) in outages
    score = 0.0

    if z is not None:
        a.hazard = z.id
        score += 45.0 * z.severity
        a.reasons.append(f"last seen inside {z.kind} zone (severity {z.severity:.0%})")

    silence = _silence_s(p, now)
    if silence is not None and silence >= SILENT_AFTER_INTERVALS * EXPECTED_PING_S:
        a.silent = True
        frac = min(silence / (SILENCE_CAP_INTERVALS * EXPECTED_PING_S), 1.0)
        sil_pts = 30.0 * frac
        mins = int(silence // 60)
        if a.outage_area and not (p.battery_pct is not None and p.battery_pct <= LOW_BATTERY_PCT):
            sil_pts *= 0.5
            a.reasons.append(f"silent {mins} min (area-wide outage likely)")
        else:
            a.reasons.append(f"silent {mins} min")
        score += sil_pts
        if p.ping_count <= 1:
            score += 10.0
            a.reasons.append("seen only once, at the start of the emergency")
        if p.battery_pct is not None and p.battery_pct <= LOW_BATTERY_PCT:
            score += 5.0
            a.reasons.append(f"battery was {p.battery_pct}% (phone likely dead)")
    elif z is not None and p.dwell_in_hazard_s >= DWELL_THRESHOLD_S:
        frac = min((p.dwell_in_hazard_s - DWELL_THRESHOLD_S) / (DWELL_CAP_S - DWELL_THRESHOLD_S), 1.0)
        score += DWELL_BASE_PTS + DWELL_MAX_EXTRA_PTS * frac
        a.reasons.append(f"stuck in hazard zone for {int(p.dwell_in_hazard_s // 60)} min")

    # Silence with no hazard info is still worth watching, never ignored.
    a.score = round(min(score, 99.0), 1)
    a.status = "RESCUE" if a.score >= RESCUE_THRESHOLD else "WATCH" if a.score >= WATCH_THRESHOLD else "OK"
    return a


def assess_all(people: Sequence[PersonStatus], zones: Sequence[HazardZone],
               now: datetime) -> dict[str, Assessment]:
    outs = outage_cells(people, now)
    return {p.id: assess(p, zones, now, outs) for p in people}


def cluster(people: Sequence[PersonStatus], assessments: dict[str, Assessment],
            statuses: tuple[str, ...] = ("RESCUE",), radius_m: float = CLUSTER_RADIUS_M) -> list[RescueTask]:
    """Single-linkage clustering of flagged people into rescue tasks, ranked by priority."""
    flagged = [p for p in people
               if p.last_location is not None and assessments[p.id].status in statuses]
    if not flagged:
        return []

    # Leader clustering: the most urgent unclaimed person seeds a task, and everyone
    # flagged within `radius_m` of them joins it. Unlike single-linkage this cannot
    # chain across a whole flooded suburb, so every task stays a compact area one
    # rescue team (or boat) can cover.
    buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, p in enumerate(flagged):
        buckets[grid_cell(p.last_location, radius_m)].append(i)

    order = sorted(range(len(flagged)), key=lambda i: (-assessments[flagged[i].id].score, flagged[i].id))
    claimed = [False] * len(flagged)
    groups: list[list[PersonStatus]] = []
    for seed in order:
        if claimed[seed]:
            continue
        sloc = flagged[seed].last_location
        cy, cx = grid_cell(sloc, radius_m)
        members = []
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for j in buckets.get((cy + dy, cx + dx), ()):
                    if not claimed[j] and haversine_m(sloc, flagged[j].last_location) <= radius_m:
                        claimed[j] = True
                        members.append(flagged[j])
        groups.append(members)

    tasks = []
    for members in groups:
        ids = sorted(m.id for m in members)
        scores = [assessments[m.id].score for m in members]
        reasons, sos = task_reasons([assessments[m.id] for m in members])
        max_score = max(scores)
        tasks.append(RescueTask(
            id="T-" + ids[0],
            location=centroid(m.last_location for m in members),
            person_ids=ids,
            max_score=max_score,
            priority=round(max_score + 10.0 * math.log2(len(members)) + (SOS_PRIORITY_BONUS if sos else 0.0), 1),
            outage_area=any(assessments[m.id].outage_area for m in members),
            reasons=reasons,
        ))
    tasks.sort(key=lambda t: (-t.priority, t.id))
    return tasks


def _duration(mins: int) -> str:
    return f"{mins // 60} h" if mins >= 120 else f"{mins} min"


def task_reasons(members: Sequence[Assessment], limit: int = MAX_TASK_REASONS) -> tuple[list[str], int]:
    """Summarise the members' reasons for the rescue team, most important first.

    A confirmed SOS is always listed first (it must never be hidden behind more common
    reasons), and the per-person silence lines are merged into one "silent up to ..."
    line. Returns (reasons, number of people who pressed SOS).
    """
    sos = 0
    silences: list[int] = []
    dwells: list[int] = []
    other: Counter = Counter()
    for a in members:
        for r in a.reasons:
            if r == "SOS pressed":
                sos += 1
            elif r.startswith("silent "):
                silences.append(int(r.split()[1]))
            elif r.startswith("stuck in hazard zone for "):
                dwells.append(int(r.split()[5]))
            else:
                other[r] += 1
    times = lambda n: f" ×{n}" if n > 1 else ""  # noqa: E731
    ranked = list(other.items())
    for minutes, what in ((silences, "silent"), (dwells, "stuck in hazard zone")):
        if minutes:
            top = _duration(max(minutes))
            ranked.append((f"{what} up to {top}" if len(minutes) > 1 else f"{what} {top}", len(minutes)))
    ranked.sort(key=lambda x: -x[1])
    out = [f"SOS pressed{times(sos)}"] if sos else []
    out += [f"{r}{times(n)}" for r, n in ranked]
    return out[:limit], sos


def match_tasks(old: dict[int, set[str]], new: Sequence[set[str]]) -> dict[int, int]:
    """Match freshly clustered tasks to the previous run's open tasks.

    Returns {index in `new`: old task id}. A new task keeps an old task's id when
    it still contains at least half of that old task's people, so the dashboard's
    task ids stay stable between detector runs (an official clicking "assign" must
    not hit a task that was just deleted and recreated under a new id). Greedy,
    biggest overlap first; each old id is used at most once.
    """
    pairs = []
    for i, ids in enumerate(new):
        for oid, prev in old.items():
            shared = len(ids & prev)
            if prev and 2 * shared >= len(prev):
                pairs.append((-shared, oid, i))
    pairs.sort()
    out: dict[int, int] = {}
    used: set[int] = set()
    for _, oid, i in pairs:
        if i not in out and oid not in used:
            out[i] = oid
            used.add(oid)
    return out


def dwell_time_s(pings: Sequence[tuple[datetime, LatLon]], zones: Sequence[HazardZone]) -> float:
    """Continuous time spent inside any hazard zone, ending at the latest ping."""
    if not pings:
        return 0.0
    ordered = sorted(pings, key=lambda x: x[0])
    end = ordered[-1][0]
    start = None
    for ts, loc in reversed(ordered):
        if hazard_at(loc, zones) is None:
            break
        start = ts
    return 0.0 if start is None else (end - start).total_seconds()


# ---------- zone sweeps: a team for a whole hazard zone ----------

SWEEP_MIN_SEVERITY = 0.4        # HIGH or worse
SWEEP_PEOPLE_PER_TEAM = 25      # one team (or boat) per this many people still inside


@dataclass
class ZoneSweep:
    zone_id: str
    severity: float
    person_ids: list[str]
    location: LatLon                   # where the people inside are (their centroid)
    priority: float
    teams: int
    reasons: list[str]


def zone_sweeps(people: Sequence[PersonStatus], zones: Sequence[HazardZone],
                names: Optional[dict[str, str]] = None) -> list[ZoneSweep]:
    """People still inside each HIGH / SEVERE zone (not checked in, not marked safe), counted in the
    most severe zone that contains them. A zone with anyone inside gets one sweep, priority =
    severity x people, so a SEVERE zone with 40 people outranks a HIGH zone with 3."""
    names = names or {}
    inside: dict[str, list[PersonStatus]] = defaultdict(list)
    by_id = {z.id: z for z in zones}
    for p in people:
        if p.last_location is None or p.checked_in or p.marked_safe:
            continue
        z = hazard_at(p.last_location, zones)
        if z is not None and z.severity >= SWEEP_MIN_SEVERITY:
            inside[z.id].append(p)
    out = []
    for zid, ps in inside.items():
        z = by_id[zid]
        n = len(ps)
        lat = sum(p.last_location[0] for p in ps) / n
        lon = sum(p.last_location[1] for p in ps) / n
        sos = sum(1 for p in ps if p.sos)
        teams = max(1, -(-n // SWEEP_PEOPLE_PER_TEAM))
        level = "SEVERE" if z.severity >= 0.6 else "HIGH"
        reasons = [f"{n} {'person' if n == 1 else 'people'} still inside {names.get(zid) or 'a hazard zone'} ({level} {round(z.severity * 100)} %)"]
        if sos:
            reasons.append(f"{sos} pressed SOS")
        reasons.append(f"suggested: {teams} team{'s' if teams > 1 else ''}")
        out.append(ZoneSweep(zid, z.severity, sorted(p.id for p in ps), (lat, lon),
                             round(z.severity * n * 10 + sos * 25, 1), teams, reasons))
    return sorted(out, key=lambda s: (-s.priority, s.zone_id))
