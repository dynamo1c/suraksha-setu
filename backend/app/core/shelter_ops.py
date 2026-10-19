"""Running a shelter with its own people: which jobs it needs, who could do them (no DB).

How many people each job needs grows with the crowd (and with the children, elderly and disabled
people in it: this is what those counts are recorded for; shelter allocation never uses them).
A gap is filled first by people already in the shelter whose skill fits, then by any adult willing
to volunteer for jobs that need no skill. Minors (under 18) are never asked. Medical jobs need a
medical skill; doctors and nurses show as "unverified" until the desk checks their ID.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

SKILLS = {
    # medical
    "doctor": "Doctor", "nurse": "Nurse", "paramedic": "Paramedic", "first_aid": "First aid trained", "pharmacist": "Pharmacist",
    # trades
    "electrician": "Electrician", "plumber": "Plumber", "carpenter": "Carpenter", "mason": "Mason", "labour": "General labour",
    # transport and water
    "driver": "Driver", "boat": "Boat owner / operator", "swimmer": "Strong swimmer", "fisher": "Fisher",
    # care and support
    "cook": "Cook", "teacher": "Teacher", "childcare": "Child care", "counsellor": "Counsellor", "translator": "Translator",
    "security": "Security", "ex_service": "Ex-serviceman",
    # trained volunteers
    "ncc_nss": "NCC / NSS volunteer", "civil_defence": "Civil Defence", "ham_radio": "Ham radio operator",
}
MEDICAL = {"doctor", "nurse", "paramedic", "first_aid", "pharmacist"}
NEEDS_ID_CHECK = {"doctor", "nurse", "pharmacist"}
RESCUE_SKILLS = {"boat", "swimmer", "fisher"}        # also counted for the rescue side (civilian boats)


@dataclass(frozen=True)
class Role:
    key: str
    label: str
    per: int                      # one person per this many occupants (0 = not by occupancy)
    min: int = 1                  # at least this many once the shelter has people
    skills: tuple = ()            # matching skills (best candidates)
    open_to_all: bool = True      # any willing adult can do it when nobody with the skill is there
    per_children: int = 0         # extra: one per this many children
    per_elderly: int = 0          # extra: one per this many elderly / disabled people


ROLES = [
    Role("registration", "Registration desk", 150, 1, ("teacher", "translator")),
    Role("food", "Food distribution", 50, 1, ("cook",)),
    Role("water", "Water and sanitation", 100, 1, ("plumber", "labour")),
    Role("cleaning", "Cleaning", 100, 1, ("labour",)),
    Role("medical", "Medical post", 200, 1, ("doctor", "nurse", "paramedic", "first_aid", "pharmacist"), open_to_all=False),
    Role("childcare", "Child-care corner", 0, 0, ("childcare", "teacher"), per_children=15),
    Role("elderly", "Elderly and disabled care", 0, 0, ("nurse", "first_aid", "counsellor"), per_elderly=10),
    Role("security", "Security and night watch", 150, 1, ("security", "ex_service", "ncc_nss", "civil_defence")),
    Role("power", "Electrician / generator", 0, 1, ("electrician",), open_to_all=False),
    Role("store", "Supply store", 300, 1, ("labour", "driver")),
]
ROLE_BY_KEY = {r.key: r for r in ROLES}
SHIFT_H = 4


@dataclass
class Crowd:
    occupants: int
    children: int = 0             # under 14
    elderly: int = 0              # elderly + disabled people recorded for the households inside


@dataclass
class Person:
    id: int
    name: str
    age: Optional[int]
    skills: set = field(default_factory=set)
    verified: set = field(default_factory=set)        # skills the desk checked
    volunteer: bool = False                           # said yes to "willing to volunteer"
    busy: bool = False                                # already holds a job this shift
    asked_role: Optional[str] = None                  # an open request waiting for an answer
    shifts_done: int = 0


def needed(role: Role, crowd: Crowd) -> int:
    if crowd.occupants <= 0:
        return 0
    n = math.ceil(crowd.occupants / role.per) if role.per else 0
    if role.per_children:
        n += math.ceil(crowd.children / role.per_children) if crowd.children else 0
    if role.per_elderly:
        n += math.ceil(crowd.elderly / role.per_elderly) if crowd.elderly else 0
    return max(n, role.min)


def needs(crowd: Crowd) -> dict[str, int]:
    return {r.key: needed(r, crowd) for r in ROLES if needed(r, crowd) > 0}


def gaps(need: dict[str, int], filled: dict[str, int]) -> dict[str, int]:
    return {k: n - filled.get(k, 0) for k, n in need.items() if n - filled.get(k, 0) > 0}


def can_be_asked(p: Person) -> bool:
    return (p.age is None or p.age >= 18) and not p.busy and p.asked_role is None


def candidates(role: Role, people: list[Person], limit: int = 5) -> list[tuple[Person, str]]:
    """Best people to ask for `role`, with why. Skill holders first (checked ones first), then
    willing adults for jobs open to all; fewer shifts already done first."""
    out = []
    for p in people:
        if not can_be_asked(p):
            continue
        match = sorted(set(role.skills) & p.skills, key=lambda s: role.skills.index(s))
        if match:
            s = match[0]
            checked = s in p.verified or s not in NEEDS_ID_CHECK
            why = SKILLS[s] + ("" if checked else " (ID not checked yet)")
            out.append((0 if checked else 1, p.shifts_done, p.name, p, why))
        elif role.open_to_all and (p.volunteer or p.skills):
            out.append((2, p.shifts_done, p.name, p, "willing to volunteer" if p.volunteer else "has skills, can help"))
    out.sort(key=lambda x: (x[0], x[1], x[2]))
    return [(x[3], x[4]) for x in out[:limit]]


def shift_window(now: datetime, ist_offset: timedelta = timedelta(hours=5, minutes=30)) -> tuple[datetime, datetime]:
    """The current 4-hour shift (00-04, 04-08 ... in Indian time)."""
    local = now + ist_offset
    start_h = (local.hour // SHIFT_H) * SHIFT_H
    start = local.replace(hour=start_h, minute=0, second=0, microsecond=0) - ist_offset
    return start, start + timedelta(hours=SHIFT_H)


def transfers(shelters: list[dict], skill_set: set = MEDICAL, role_key: str = "medical") -> list[dict]:
    """Shelters with more medical people than their medical post needs, and shelters with a medical
    gap: suggested moves (a team gives the ride). Input: [{id, name, gap, spare}]."""
    givers = sorted([s for s in shelters if s["spare"] > 0], key=lambda s: -s["spare"])
    takers = sorted([s for s in shelters if s["gap"] > 0], key=lambda s: -s["gap"])
    out = []
    for t in takers:
        need = t["gap"]
        for g in givers:
            if need <= 0:
                break
            k = min(need, g["spare"])
            if k > 0:
                out.append({"from": g["id"], "from_name": g["name"], "to": t["id"], "to_name": t["name"], "people": k, "role": role_key})
                g["spare"] -= k
                need -= k
    return out
