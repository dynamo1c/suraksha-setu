"""Which rescue team should take a task: an explainable ranking (no DB, no network).

Every team gets an estimated time until it can be at the task, plus penalties that stand for real
problems, and every number comes with a reason a dashboard can print:

    eta      = time until the team is free (a busy team finishes its current work first)
             + travel time (road route for vehicle / foot teams, straight line at boat speed)
    penalty  = extra trips when the task has more people than the team has seats
             + a stale position (the team's phone has not reported for a while)
    bonus    = the right kind of team (a boat for a flooded area, a medical team for a medical need)

A vehicle team cannot drive into a flooded area: it is listed as unsuitable, never suggested.
Off-duty teams and teams that raised TEAM SOS are left out.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

BOAT_SPEED_MS = 8 / 3.6          # a rescue boat in flood water, ~8 km/h
STRAIGHT_DETOUR = 1.3            # straight line x 1.3 when no road route is known
SPEEDS_MS = {"foot": 4.5 / 3.6, "vehicle": 25 / 3.6, "medical": 25 / 3.6, "supply": 25 / 3.6}
BUSY_TASK_S = 20 * 60            # a task a team holds keeps it ~20 min (travel + on scene)
ON_SCENE_S = 12 * 60             # a task it is already at: ~12 min left
STALE_S = 15 * 60                # a position older than this is uncertain
STALE_PENALTY_S = 10 * 60
NO_POSITION_PENALTY_S = 30 * 60
RIGHT_KIND_BONUS_S = 5 * 60
OUT = {"off_duty", "sos"}


@dataclass
class TeamIn:
    id: int
    name: str
    kind: str                            # boat | vehicle | foot | medical | supply
    capacity: int
    status: str                          # available | busy | backup | off_duty | sos
    lat: Optional[float] = None
    lon: Optional[float] = None
    fix_age_s: Optional[float] = None    # how old the position is
    held: list[str] = field(default_factory=list)   # statuses of the active tasks the team holds


@dataclass
class TaskIn:
    id: int
    lat: float
    lon: float
    people: int
    priority: float = 0.0
    flooded: bool = False                # inside a flood / surge zone, or roads there are blocked by water
    medical: bool = False                # a medical reason, reply or need


@dataclass
class Suggestion:
    team_id: int
    team: str
    kind: str
    eta_s: float                         # free in + travel
    score_s: float                       # eta + penalties - bonuses (lower is better)
    distance_m: Optional[float]
    travel_s: Optional[float]
    free_in_s: float
    trips: int
    ok: bool                             # False = listed for information only (e.g. a vehicle into a flood)
    reasons: list[str]

    def as_dict(self) -> dict:
        return {"team_id": self.team_id, "team": self.team, "kind": self.kind, "eta_min": round(self.eta_s / 60),
                "score": round(self.score_s / 60, 1), "distance_m": None if self.distance_m is None else round(self.distance_m),
                "travel_min": None if self.travel_s is None else round(self.travel_s / 60), "free_in_min": round(self.free_in_s / 60),
                "trips": self.trips, "ok": self.ok, "reasons": self.reasons}


# travel(team, task) -> (distance_m, time_s) or None when no route exists
TravelFn = Callable[[TeamIn, TaskIn], Optional[tuple[float, float]]]


def free_in_s(team: TeamIn) -> float:
    """How long until the team can start a new task."""
    if not team.held:
        return 0.0
    return sum(ON_SCENE_S if s in ("on_scene", "searching", "awaiting_confirm") else BUSY_TASK_S for s in team.held)


def straight_travel(team: TeamIn, task: TaskIn, dist_m: float) -> float:
    if team.kind == "boat":
        return dist_m / BOAT_SPEED_MS
    return dist_m * STRAIGHT_DETOUR / SPEEDS_MS.get(team.kind, SPEEDS_MS["foot"])


def assess(team: TeamIn, task: TaskIn, travel: TravelFn) -> Optional[Suggestion]:
    """One team for one task, or None if the team cannot take tasks at all (off duty, SOS)."""
    if team.status in OUT:
        return None
    reasons: list[str] = []
    ok = True
    penalty = 0.0
    bonus = 0.0
    free = free_in_s(team)
    if free:
        reasons.append(f"busy: free in ~{round(free / 60)} min")
    if team.status == "backup":
        reasons.append("asked for backup itself")
        penalty += 15 * 60

    if task.flooded and team.kind in ("vehicle", "medical", "supply"):
        ok = False
        reasons.append("cannot drive into the flooded area")
    if task.flooded and team.kind == "boat":
        bonus += RIGHT_KIND_BONUS_S
        reasons.append("boat for a flooded area")
    if task.medical and team.kind == "medical":
        bonus += RIGHT_KIND_BONUS_S
        reasons.append("medical team for a medical need")

    dist = tt = None
    if team.lat is None or team.lon is None:
        penalty += NO_POSITION_PENALTY_S
        reasons.append("position unknown")
        travel_s = 30 * 60.0
    else:
        r = travel(team, task)
        if r is None:
            ok = False
            reasons.append("no safe route")
            travel_s = 0.0
        else:
            dist, tt = r
            travel_s = tt
            reasons.insert(0, f"{dist / 1000:.1f} km · ~{max(1, round(tt / 60))} min")
        if team.fix_age_s is not None and team.fix_age_s > STALE_S:
            penalty += STALE_PENALTY_S
            reasons.append(f"position {round(team.fix_age_s / 60)} min old")

    trips = max(1, -(-task.people // max(1, team.capacity)))       # ceil
    if trips > 1:
        # every extra trip = there and back again
        penalty += (trips - 1) * 2 * travel_s
        reasons.append(f"{team.capacity} seats for {task.people} people: {trips} trips")
    else:
        reasons.append(f"{team.capacity} seats ✓")

    eta = free + travel_s
    return Suggestion(team.id, team.name, team.kind, eta, eta + penalty - bonus, dist, tt, free, trips, ok, reasons)


def rank(task: TaskIn, teams: list[TeamIn], travel: TravelFn) -> list[Suggestion]:
    """Usable teams first, best (lowest score) first; unsuitable ones after, for information."""
    out = [s for s in (assess(t, task, travel) for t in teams) if s is not None]
    return sorted(out, key=lambda s: (not s.ok, s.score_s))


def plan(tasks: list[TaskIn], teams: list[TeamIn], travel: TravelFn) -> list[tuple[TaskIn, Suggestion]]:
    """A dispatch plan for the waiting tasks: highest priority first, each gets the best team still
    free in this plan. A team given a task here counts as busy with it for the tasks after."""
    by_id = {t.id: TeamIn(**{**t.__dict__, "held": list(t.held)}) for t in teams}
    result = []
    for task in sorted(tasks, key=lambda t: -t.priority):
        cands = [s for s in rank(task, list(by_id.values()), travel) if s.ok]
        if not cands:
            continue
        best = cands[0]
        result.append((task, best))
        by_id[best.team_id].held.append("assigned")
        # the team will be at this task afterwards
        by_id[best.team_id].lat, by_id[best.team_id].lon = task.lat, task.lon
    return result
