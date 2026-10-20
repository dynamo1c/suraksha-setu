"""SMS protocol for no-data and feature-phone users.

Two kinds of inbound SMS reach the gateway phone:

1. Automatic location pings from the app when there is no mobile data:
       SS <lat> <lon> <battery%> <unix_time>
   e.g. "SS 12.9716 80.2209 42 1701590400"   (fits easily in one 160-char SMS)

2. Commands typed by people on any phone (case-insensitive):
       SAFE                 -> I am safe
       HELP [message]       -> I need rescue (SOS)
       SHELTER <pincode>    -> which shelter should I go to?
       STATUS               -> what is my current assignment?
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

_PING = re.compile(
    r"^SS\s+(-?\d{1,2}\.\d+)\s+(-?\d{1,3}\.\d+)\s+(\d{1,3})\s+(\d{9,11})\s*$", re.IGNORECASE
)
_PIN = re.compile(r"\b(\d{6})\b")


@dataclass
class SmsCommand:
    kind: str                        # PING | SAFE | HELP | SHELTER | STATUS | UNKNOWN
    lat: Optional[float] = None
    lon: Optional[float] = None
    battery_pct: Optional[int] = None
    sent_at: Optional[datetime] = None
    pincode: Optional[str] = None
    text: str = ""


def parse(body: str) -> SmsCommand:
    raw = (body or "").strip()
    m = _PING.match(raw)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return SmsCommand(
                "PING", lat=lat, lon=lon,
                battery_pct=min(int(m.group(3)), 100),
                sent_at=datetime.fromtimestamp(int(m.group(4)), tz=timezone.utc),
            )
        return SmsCommand("UNKNOWN", text=raw)

    upper = raw.upper()
    word = upper.split(maxsplit=1)[0] if upper else ""
    rest = raw.split(maxsplit=1)[1] if len(raw.split(maxsplit=1)) > 1 else ""

    if word in {"SAFE", "OK", "SAFE."}:
        return SmsCommand("SAFE", text=rest)
    if word in {"HELP", "SOS", "RESCUE"}:
        return SmsCommand("HELP", text=rest)
    if word == "SHELTER":
        pin = _PIN.search(rest)
        return SmsCommand("SHELTER", pincode=pin.group(1) if pin else None, text=rest)
    if word == "STATUS":
        return SmsCommand("STATUS")
    return SmsCommand("UNKNOWN", text=raw)


def format_ping(lat: float, lon: float, battery_pct: int, sent_at: datetime) -> str:
    """What the app sends when it has no data connection (5 decimal places ~1 m)."""
    return f"SS {lat:.5f} {lon:.5f} {int(battery_pct)} {int(sent_at.timestamp())}"


HELP_TEXT = "Suraksha Setu: reply SAFE, HELP <message>, SHELTER <pincode> or STATUS. Emergency: dial 112."


def reply_for(cmd: SmsCommand, shelter_line: Optional[str] = None, located: bool = True) -> Optional[str]:
    """Reply text for a command. Pings get no reply (saves the sender's battery and credit).
    `located`: the server knows where this phone (or its household) is; a keypad phone that never
    sent a location is told a call-back is coming instead of "your location is with the team"."""
    if cmd.kind == "PING":
        return None
    if cmd.kind == "SAFE":
        return "Marked SAFE. Stay where you are if it is safe, or go to your shelter. Dial 112 if this changes."
    if cmd.kind == "HELP":
        if not located:
            return ("HELP received. We do not have your location: the control room will call this number. "
                    "Keep the phone on. Stay on high ground. Dial 112.")
        return "HELP received. Your location is with the rescue team. Stay on high ground and keep your phone on. Dial 112."
    if cmd.kind in {"SHELTER", "STATUS"}:
        if shelter_line:
            return f"Your shelter: {shelter_line}. Reply HELP if you cannot reach it."
        if cmd.kind == "SHELTER" and not cmd.pincode:
            return "Send SHELTER followed by your 6-digit pincode, e.g. SHELTER 600042."
        if cmd.kind == "STATUS":
            return "No shelter for this number yet. Send SHELTER and your 6-digit PIN code, e.g. SHELTER 600042. Reply HELP if in danger."
        return "No shelter found yet. Reply HELP if you are in danger. Dial 112."
    return HELP_TEXT
