"""Rescue task lifecycle (docs/RESCUE_WORKFLOW.md, docs/RESCUE_CONTRACT.md), as pure rules.

A task moves only through the transitions below; anything else is refused with a reason the
team app or dashboard can show. The database side (services/rescue.py) applies the outcome,
writes the event, and tells the phones.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

OPEN, ASSIGNED, EN_ROUTE, ON_SCENE = "open", "assigned", "en_route", "on_scene"
SEARCHING, AWAITING, CLOSED, DISMISSED, CANCELLED = "searching", "awaiting_confirm", "closed", "dismissed", "cancelled"
LEGACY_FINAL = {"done", "false_alarm"}              # statuses written before 19 Oct
FINAL = {CLOSED, DISMISSED, CANCELLED} | LEGACY_FINAL
ACTIVE = {OPEN, ASSIGNED, EN_ROUTE, ON_SCENE, SEARCHING, AWAITING}
WITH_TEAM = ACTIVE - {OPEN}                         # a team holds it: the detector leaves its people alone

WAIT = timedelta(minutes=10)                        # "can you see the team?" before a dismissal is allowed
CANCEL_WINDOW = timedelta(minutes=2)                # a citizen may take back a NEED HELP pressed by mistake
REOPEN_WINDOW = timedelta(hours=6)                  # a dismissed SOS reopens if the phone shows up again
BOOST_NO = 50                                       # "No, I was not rescued": straight to the top
BOOST_CANT_REACH = 30


@dataclass
class TaskView:
    status: str
    kind: str = "cluster"                           # cluster (people) | zone (sweep)
    team: Optional[int] = None
    question: Optional[str] = None                  # confirm | see_team
    question_at: Optional[datetime] = None
    question_deadline: Optional[datetime] = None
    reply_at: Optional[datetime] = None


@dataclass
class Outcome:
    ok: bool
    status: str
    event: str
    error: str = ""
    question: Optional[str] = None
    question_deadline: Optional[datetime] = None
    keep_question: bool = False                     # leave question fields as they are
    clear_team: bool = False
    resolve_sos: bool = False                       # the people's SOS is over (closed / dismissed / cancelled)
    mark_safe: bool = False                         # the citizen confirmed the rescue
    boost: int = 0
    notify: list[str] = field(default_factory=list)  # who must hear about it: citizen | team | cc


def _no(t: TaskView, msg: str, event: str) -> Outcome:
    return Outcome(False, t.status, event, error=msg, keep_question=True)


def dismiss_allowed(t: TaskView, now: datetime) -> bool:
    """Only after "can you see the team?" went unanswered for the whole wait."""
    return (t.status == SEARCHING and t.question == "see_team" and t.question_deadline is not None
            and now >= t.question_deadline and (t.reply_at is None or (t.question_at and t.reply_at < t.question_at)))


def team_action(t: TaskView, action: str, now: datetime, wait: timedelta = WAIT) -> Outcome:
    """What a team's ACTION does to the task (actions 8-11 are team-wide and never reach here)."""
    s = t.status
    if s in FINAL:
        return _no(t, f"the task is already {s.replace('_', ' ')}", action)
    if s == OPEN and action != "accept":
        return _no(t, "the task is not assigned to a team", action)
    if action == "accept":
        if s not in (OPEN, ASSIGNED):
            return Outcome(True, s, "accept", keep_question=True)           # already working on it: harmless
        return Outcome(True, ASSIGNED, "accept", keep_question=True, notify=["cc"])
    if action == "en_route":
        if s not in (ASSIGNED, EN_ROUTE):
            return _no(t, "the team is past 'on the way'", action)
        return Outcome(True, EN_ROUTE, "en_route", keep_question=True, notify=["citizen", "cc"])
    if action == "on_scene":
        if s not in (ASSIGNED, EN_ROUTE, SEARCHING, ON_SCENE):
            return _no(t, "not possible now", action)
        return Outcome(True, ON_SCENE, "on_scene", notify=["citizen", "cc"])
    if action == "rescued":
        if t.kind == "zone":
            return Outcome(True, CLOSED, "rescued", resolve_sos=True, notify=["cc"])
        return Outcome(True, AWAITING, "rescued", question="confirm", notify=["citizen", "cc"])
    if action == "not_found":
        if s not in (ASSIGNED, EN_ROUTE, ON_SCENE):
            return _no(t, "the team must be on the way or on scene", action)
        return Outcome(True, SEARCHING, "not_found", question="see_team", question_deadline=now + wait,
                       notify=["citizen", "cc"])
    if action == "dismiss":
        if not dismiss_allowed(t, now):
            if s != SEARCHING:
                return _no(t, "tap 'not found' first: the person is asked if they can see you", action)
            if t.reply_at is not None and t.question_at is not None and t.reply_at >= t.question_at:
                return _no(t, "the person replied: keep searching", action)
            left = int(((t.question_deadline or now) - now).total_seconds() // 60) + 1
            return _no(t, f"wait for a reply: {left} min left", action)
        return Outcome(True, DISMISSED, "dismiss", resolve_sos=True, notify=["citizen", "cc"])
    if action == "cant_reach":
        if s not in (ASSIGNED, EN_ROUTE):
            return _no(t, "not possible now", action)
        return Outcome(True, OPEN, "cant_reach", clear_team=True, boost=BOOST_CANT_REACH, notify=["citizen", "cc"])
    return _no(t, f"unknown action {action}", action)


def citizen_reply(t: TaskView, reply: str, now: datetime, sos_at: Optional[datetime] = None) -> Outcome:
    """What a citizen's REPLY does. A reply is always recorded (keep_question=False clears the question)."""
    s = t.status
    if s in FINAL:
        return _no(t, f"the task is already {s.replace('_', ' ')}", reply)
    if reply == "cancel_sos":
        if s not in (OPEN, ASSIGNED) or (sos_at is not None and now - sos_at > CANCEL_WINDOW):
            return _no(t, "too late to cancel: tell the team in a message", reply)
        return Outcome(True, CANCELLED, "cancel_sos", resolve_sos=True, notify=["team", "cc", "citizen"])
    if reply in ("rescued_yes", "see_team_yes"):
        return Outcome(True, CLOSED, reply, resolve_sos=True, mark_safe=True, notify=["team", "cc", "citizen"])
    if reply == "rescued_no":
        # The team is still nearby: it keeps the task (or it goes back to the queue if none), at the top.
        return Outcome(True, ASSIGNED if t.team else OPEN, reply, boost=BOOST_NO, notify=["team", "cc", "citizen"])
    if reply == "see_team_no":
        # "I can't see the team": the team keeps searching, and may no longer dismiss.
        # The question stays on record (its time is what blocks a dismissal); the phone stops asking it.
        return Outcome(True, SEARCHING if s == SEARCHING else s, reply, keep_question=True, notify=["team", "cc", "citizen"])
    return _no(t, f"unknown reply {reply}", reply)


def checked_in(t: TaskView) -> Optional[Outcome]:
    """A check-in at a shelter counts as confirmation for a task waiting for it."""
    if t.status in (AWAITING, ON_SCENE, SEARCHING):
        return Outcome(True, CLOSED, "checked_in", resolve_sos=True, notify=["team", "cc", "citizen"])
    return None


def marked_safe(t: TaskView) -> Optional[Outcome]:
    """The person pressed I'M SAFE: for their own rescue that is the confirmation (or the end of it)."""
    if t.status in ACTIVE:
        return Outcome(True, CLOSED, "marked_safe", resolve_sos=True, notify=["team", "cc", "citizen"])
    return None


def should_reopen(status: str, closed_at: Optional[datetime], heard_at: datetime) -> bool:
    """A dismissed SOS comes back when the phone is heard again (outside a shelter) within the window."""
    return status == DISMISSED and closed_at is not None and closed_at < heard_at <= closed_at + REOPEN_WINDOW
