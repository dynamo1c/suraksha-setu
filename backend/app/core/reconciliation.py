"""Who is accounted for?

Compares everyone registered in the emergency zone against shelter check-ins,
"I'm safe" reports and open rescue tasks, and breaks it down by area so
officials can see where the gaps are.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .stranded import Assessment


@dataclass
class AreaCount:
    area: str
    total: int = 0
    in_shelter: int = 0
    safe_elsewhere: int = 0
    needs_rescue: int = 0
    watch: int = 0
    unaccounted: int = 0


@dataclass
class Reconciliation:
    total: int
    counts: dict[str, int]
    by_area: list[AreaCount] = field(default_factory=list)
    split_groups: list[str] = field(default_factory=list)   # groups with some members safe and others not


def reconcile(assessments: dict[str, Assessment], checked_in: set[str],
              area_of: dict[str, str], group_of: dict[str, str]) -> Reconciliation:
    def bucket(pid: str) -> str:
        a = assessments.get(pid)
        if pid in checked_in:
            return "in_shelter"
        if a is None or a.status == "UNKNOWN":
            return "unaccounted"
        if a.status == "SAFE":
            return "safe_elsewhere"
        if a.status == "RESCUE":
            return "needs_rescue"
        if a.status == "WATCH":
            return "watch"
        return "unaccounted"   # pinging normally but not yet safe: still on the move

    counts: Counter = Counter()
    areas: dict[str, AreaCount] = {}
    groups: dict[str, set[str]] = defaultdict(set)

    people = set(assessments) | checked_in
    for pid in people:
        b = bucket(pid)
        counts[b] += 1
        name = area_of.get(pid, "unknown")
        ac = areas.setdefault(name, AreaCount(name))
        ac.total += 1
        setattr(ac, b, getattr(ac, b) + 1)
        if pid in group_of:
            groups[group_of[pid]].add("safe" if b in {"in_shelter", "safe_elsewhere"} else "not_safe")

    split = sorted(g for g, states in groups.items() if states == {"safe", "not_safe"})
    by_area = sorted(areas.values(), key=lambda a: (-(a.needs_rescue + a.unaccounted), a.area))
    return Reconciliation(len(people), dict(counts), by_area, split)
