"""Shelter allocation.

Assigns *units* (a family/group, or one person) to shelters so that:
  1. a group is never split across shelters,
  2. no shelter is filled beyond capacity,
  3. people in the most dangerous areas are placed first,
  4. each unit goes to a nearby, reachable shelter, with a mild preference for
     emptier shelters so load spreads out instead of the closest one jamming,
  5. nobody is sent to a shelter inside a HIGH/SEVERE hazard zone (severity >= 0.4)
     while a safe shelter still has room; shelters in milder zones cost a bit more.

Reachability and distance come from a pluggable `distance_fn`. In production
this calls the routing engine (which already avoids blocked roads); returning
None means "no safe route". The default uses straight-line distance with a
detour factor so the algorithm works with no routing engine at all.

`rebalance` re-runs allocation after something changes (a shelter closes or
fills, a road is blocked) while keeping everyone whose assignment is still
valid where they are. Moving people who are already on their way causes
confusion, so churn is kept to the minimum.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from .geo import LatLon, haversine_m

DETOUR_FACTOR = 1.3      # road distance is typically ~1.3x straight-line in Indian cities
LOAD_WEIGHT = 0.5        # how strongly we prefer emptier shelters (0 = nearest only)
UNSAFE_HAZARD = 0.4      # shelter inside a zone this severe (HIGH/SEVERE) = last resort only
HAZARD_WEIGHT = 1.0      # milder zones: cost x (1 + weight * severity)
MOVE_SAVING = 0.4        # rebalance moves a household to a new shelter only if it is >= 40 % closer ...
MOVE_MIN_M = 500         # ... and at least 500 m closer (smaller gains are not worth the confusion)


@dataclass(frozen=True)
class Unit:
    id: str
    location: LatLon
    size: int
    hazard: float = 0.0          # 0..1 severity at the unit's location


@dataclass
class Shelter:
    id: str
    location: LatLon
    capacity: int
    occupied: int = 0            # people already inside (checked in) and not in this allocation
    open: bool = True
    hazard: float = 0.0          # 0..1 severity of the hazard zone the shelter sits in (0 = none)

    @property
    def free(self) -> int:
        return max(self.capacity - self.occupied, 0)

    @property
    def unsafe(self) -> bool:
        return self.hazard >= UNSAFE_HAZARD


@dataclass
class Assignment:
    unit_id: str
    shelter_id: Optional[str]
    distance_m: Optional[float]
    reason: str = ""


@dataclass
class AllocationResult:
    assignments: dict[str, Assignment] = field(default_factory=dict)
    load: dict[str, int] = field(default_factory=dict)            # people allocated per shelter (excl. `occupied`)
    changed: list[str] = field(default_factory=list)              # unit ids whose shelter changed (rebalance only)

    @property
    def unassigned(self) -> list[Assignment]:
        return [a for a in self.assignments.values() if a.shelter_id is None]


DistanceFn = Callable[[LatLon, LatLon], Optional[float]]


def straight_line_distance(a: LatLon, b: LatLon) -> Optional[float]:
    return haversine_m(a, b) * DETOUR_FACTOR


def _priority_key(u: Unit):
    # Most dangerous first; among equals, bigger groups first (harder to fit); id for determinism.
    return (-u.hazard, -u.size, u.id)


def _cost(dist: float, shelter: Shelter, load: int, size: int) -> float:
    fill_after = (shelter.occupied + load + size) / shelter.capacity if shelter.capacity else 1.0
    return dist * (1.0 + LOAD_WEIGHT * fill_after) * (1.0 + HAZARD_WEIGHT * shelter.hazard)


def allocate(
    units: list[Unit],
    shelters: list[Shelter],
    distance_fn: DistanceFn = straight_line_distance,
    max_distance_m: Optional[float] = None,
    _preset: Optional[dict[str, str]] = None,
) -> AllocationResult:
    """Greedy, priority-ordered allocation. Deterministic for the same input."""
    by_id = {s.id: s for s in shelters if s.open and s.capacity > 0}
    result = AllocationResult(load={sid: 0 for sid in by_id})
    preset = _preset or {}

    ordered = sorted(units, key=_priority_key)

    # Rebalance pass 1: keep every still-valid previous assignment before placing
    # anyone new, so people already on their way are never bumped by newcomers.
    # A shelter that has since ended up inside a HIGH/SEVERE zone is no longer valid.
    for u in ordered:
        prev = preset.get(u.id)
        if prev in by_id and not by_id[prev].unsafe:
            s = by_id[prev]
            d = distance_fn(u.location, s.location)
            if d is not None and result.load[prev] + u.size <= s.free:
                result.load[prev] += u.size
                result.assignments[u.id] = Assignment(u.id, prev, d, "kept")

    # Pass 1b: a kept unit moves only when a safe shelter MUCH closer has room after everyone kept
    # (e.g. one was opened next door after people were sent across town). The load-spreading cost
    # never sends anyone more than 1.5x the nearest distance, so this cannot undo its own choices.
    if preset:
        for u in ordered:
            a = result.assignments.get(u.id)
            if a is None or a.reason != "kept" or a.distance_m is None:
                continue
            best = None
            for s in by_id.values():
                if s.id == a.shelter_id or s.unsafe or result.load[s.id] + u.size > s.free:
                    continue
                d = distance_fn(u.location, s.location)
                if d is not None and d <= a.distance_m * (1 - MOVE_SAVING) and a.distance_m - d >= MOVE_MIN_M \
                        and (best is None or (d, s.id) < (best[0], best[1].id)):
                    best = (d, s)
            if best is not None:
                d, s = best
                result.load[a.shelter_id] -= u.size
                result.load[s.id] += u.size
                result.assignments[u.id] = Assignment(u.id, s.id, d, "moved: closer shelter opened")

    for u in ordered:
        if u.id in result.assignments:
            continue
        # best[unsafe] = (cost, shelter, distance): safe shelters always win; one inside a
        # HIGH/SEVERE zone is used only when no safe shelter within reach has room.
        best: dict[bool, tuple[float, Shelter, float]] = {}
        saw_reachable = False
        for s in by_id.values():
            d = distance_fn(u.location, s.location)
            if d is None or (max_distance_m is not None and d > max_distance_m):
                continue
            saw_reachable = True
            if result.load[s.id] + u.size > s.free:
                continue
            c = _cost(d, s, result.load[s.id], u.size)
            cur = best.get(s.unsafe)
            if cur is None or c < cur[0] or (c == cur[0] and s.id < cur[1].id):
                best[s.unsafe] = (c, s, d)

        pick = best.get(False) or best.get(True)
        if pick is None:
            reason = "all reachable shelters full" if saw_reachable else "no reachable shelter"
            result.assignments[u.id] = Assignment(u.id, None, None, reason)
        else:
            _, s, d = pick
            result.load[s.id] += u.size
            reason = "assigned (last resort: shelter in hazard zone)" if s.unsafe else "assigned"
            result.assignments[u.id] = Assignment(u.id, s.id, d, reason)

    return result


def rebalance(
    units: list[Unit],
    shelters: list[Shelter],
    previous: dict[str, Optional[str]],
    distance_fn: DistanceFn = straight_line_distance,
    max_distance_m: Optional[float] = None,
) -> AllocationResult:
    """Re-allocate after a change, keeping valid previous assignments in place.

    `previous` maps unit_id -> shelter_id (or None). Units are only moved when
    their shelter closed, became unreachable or unsafe, no longer has room, or a
    shelter at least MOVE_SAVING and MOVE_MIN_M closer has room.
    """
    preset = {uid: sid for uid, sid in previous.items() if sid is not None}
    result = allocate(units, shelters, distance_fn, max_distance_m, _preset=preset)
    result.changed = sorted(
        uid for uid, a in result.assignments.items() if previous.get(uid) != a.shelter_id
    )
    return result
