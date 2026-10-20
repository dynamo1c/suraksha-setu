"""Plain-language reading of a Wire v1 text ("S2 ...", "S2R ...", ...) for the dashboard's SMS log,
so an official (or a judge) sees what a 20-character text carried. Pure: no DB."""
from __future__ import annotations

from typing import Optional

from . import wire


def _pct(n: Optional[int]) -> str:
    return f" · battery {n} %" if n is not None else ""


def _uplink(body: str) -> str:
    u = wire.decode_uplink(wire.b64d(body))
    raw = len(wire.b64d(body))
    parts = [f"app packet #{u.seq}", f"{len(u.fixes)} location fix{'es' if len(u.fixes) != 1 else ''}"]
    if u.sos:
        parts.append("HELP" + (f" “{u.note}”" if u.note else ""))
    elif u.note:
        parts.append(f"note “{u.note}”")
    if u.safe:
        parts.append("I'M SAFE")
    if u.at_shelter:
        parts.append(f"arrived at shelter #{u.at_shelter}")
    if u.report:
        parts.append(f"report: {wire.REPORT_KINDS.get(u.report, 'other').replace('_', ' ')}"
                     + (f", {u.report_people} people" if u.report_people else ""))
    if u.reply:
        parts.append(f"answer: {wire.REPLY_KINDS.get(u.reply, '?').replace('_', ' ')}")
    if u.msg:
        parts.append(f"message “{u.msg}”")
    if u.action:
        parts.append(f"team: {wire.ACTIONS.get(u.action, '?').replace('_', ' ')}" + (f" task #{u.action_task}" if u.action_task else ""))
    return " · ".join(parts) + _pct(u.battery_pct) + f" ({raw} bytes)"


def explain(text: Optional[str]) -> Optional[str]:
    """What a Wire text says, or None for plain text (HELP / SAFE / SHELTER ...) or a broken packet."""
    if not text:
        return None
    t = text.strip()
    try:
        if t.startswith(wire.SMS_DOWN_PREFIX):
            r = wire.parse_route_sms(t)
            return f"route update: shelter #{r.shelter_id}, {r.distance_m / 1000:.1f} km ({r.reason}), {len(r.coords)} points of the line"
        if t.startswith(wire.SMS_EMERGENCY_PREFIX):
            e = wire.parse_emergency_sms(t)
            return f"emergency declared: “{e.name}” ({e.kind}): the app switches to emergency mode"
        if t.startswith(wire.SMS_ACK_PREFIX):
            a = wire.parse_ack_sms(t)
            return f"receipt: packet #{a.seq} arrived (the phone shows “delivered”)"
        if t.startswith(wire.SMS_TASK_PREFIX):
            k = wire.parse_task_sms(t)
            q = f", asks “{k.question}”" if k.question else ""
            d = f", {k.team_distance_m} m away" if k.team_distance_m else ""
            return f"rescue #{k.task_id}: {k.status.replace('_', ' ')}{' · ' + k.team if k.team else ''}{d}{q}"
        if t.startswith(wire.SMS_MSG_PREFIX):
            mm = wire.parse_msg_sms(t)
            return f"message in rescue #{mm.task_id} from {mm.name or mm.sender}: “{mm.text}”"
        if t.startswith(wire.SMS_ASSIGN_PREFIX):
            k = wire.parse_assign_sms(t)
            return f"task #{k.task_id} for the team: {k.people} people at {k.lat:.4f}, {k.lon:.4f} ({k.label})"
        if t.startswith(wire.SMS_UP_PREFIX):
            packets = [p.strip() for p in t.split("S2 ") if p.strip()]
            return " | ".join(_uplink(p) for p in packets)
    except (wire.WireError, ValueError, KeyError, IndexError):
        return "Wire text that could not be read"
    return None


def explain_reply(text: Optional[str]) -> Optional[str]:
    """A gateway reply may hold several texts joined with " | "."""
    if not text:
        return None
    parts = [explain(p) for p in text.split(" | ")]
    parts = [p for p in parts if p]
    return " | ".join(parts) or None
